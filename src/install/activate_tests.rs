use super::*;
use std::cell::RefCell;

type Hook = Box<dyn Fn(&str, &Path) -> io::Result<()>>;
thread_local!(pub(super) static HOOK: RefCell<Option<Hook>> = const { RefCell::new(None) });

struct Fixture(PathBuf);

impl Drop for Fixture {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn fixture() -> (Fixture, PathBuf, PathBuf) {
    HOOK.with(|h| h.borrow_mut().take());
    let seq = SEQ.fetch_add(1, Ordering::Relaxed);
    let base = std::env::temp_dir().join(format!("ccc-activate-{}-{seq}", process::id()));
    let _ = fs::remove_dir_all(&base);
    fs::create_dir_all(&base).unwrap();
    let base = fs::canonicalize(&base).unwrap();
    let (root, skills) = (base.join("wave"), base.join("skills"));
    for dir in ["build-a", "build-b", "build-c"].map(|n| root.join(n)) {
        fs::create_dir_all(dir).unwrap();
    }
    fs::create_dir_all(&skills).unwrap();
    symlink(root.join("build-a"), root.join("current")).unwrap();
    (Fixture(base), root, skills)
}

fn set_hook(f: impl Fn(&str, &Path) -> io::Result<()> + 'static) {
    HOOK.with(|h| *h.borrow_mut() = Some(Box::new(f)));
}

fn link(path: &Path) -> Option<PathBuf> {
    fs::read_link(path).ok()
}

fn untouched(root: &Path, skills: &Path) -> bool {
    let mut names = fs::read_dir(root).unwrap().map(|e| e.unwrap().file_name());
    let staged = names.any(|n| n.to_string_lossy().contains(".ccc-tmp-"));
    !staged && NAMES.iter().all(|n| link(&skills.join(n)).is_none())
}

#[test]
fn success_links_skills_and_switches() {
    let (_f, root, skills) = fixture();
    let [a, b] = ["build-a", "build-b"].map(|n| root.join(n));
    symlink(root.join("current/.agents/skills/ccc"), skills.join("ccc")).unwrap();
    publish(&root, &skills, Some(&a), None, &b).unwrap();
    assert_eq!(link(&root.join("current")), Some(b.clone()));
    assert_eq!(link(&root.join("previous")), Some(a.clone()));
    for n in NAMES {
        assert_eq!(
            link(&skills.join(n)),
            Some(root.join("current/.agents/skills").join(n))
        );
    }
    assert!(a.is_dir() && b.is_dir());
    assert_eq!(fs::read_dir(&root).unwrap().count(), 5);
}

#[test]
fn conflicts_and_stale_previous_are_rejected() {
    let (_f, root, skills) = fixture();
    let [a, b, c] = ["build-a", "build-b", "build-c"].map(|n| root.join(n));
    fs::write(skills.join("cgo"), "user").unwrap();
    symlink("/nonexistent/elsewhere", skills.join("cready")).unwrap();
    let err = publish(&root, &skills, Some(&a), None, &b).unwrap_err();
    assert_eq!(err.kind(), ErrorKind::AlreadyExists);
    assert_eq!(fs::read_to_string(skills.join("cgo")).unwrap(), "user");
    assert!(link(&skills.join("ccc")).is_none() && link(&root.join("previous")).is_none());
    fs::remove_file(skills.join("cgo")).unwrap();
    fs::remove_file(skills.join("cready")).unwrap();
    symlink(&c, root.join("previous")).unwrap();
    let err = publish(&root, &skills, Some(&a), Some(&a), &b).unwrap_err();
    assert_eq!(err.kind(), ErrorKind::AlreadyExists, "{err}");
    assert_eq!(link(&root.join("previous")), Some(c));
    assert_eq!(link(&root.join("current")), Some(a));
    assert!(untouched(&root, &skills));
}

#[test]
fn rollback_after_previous_switch() {
    let (_f, root, skills) = fixture();
    let [a, b, c] = ["build-a", "build-b", "build-c"].map(|n| root.join(n));
    symlink(&c, root.join("previous")).unwrap();
    set_hook(|point, _| match point {
        "before_current" => Err(io::Error::other("injected")),
        _ => Ok(()),
    });
    let err = publish(&root, &skills, Some(&a), Some(&c), &b)
        .unwrap_err()
        .to_string();
    assert!(
        err.contains("injected") && !err.contains("rollback failed"),
        "{err}"
    );
    assert_eq!(link(&root.join("previous")), Some(c));
    assert_eq!(link(&root.join("current")), Some(a));
    assert!(untouched(&root, &skills) && b.is_dir());
}

#[test]
fn first_install_failure_keeps_existing_skill_link() {
    let (_f, root, skills) = fixture();
    fs::remove_file(root.join("current")).unwrap();
    let b = root.join("build-b");
    let kept = skills.join(NAMES[0]);
    let target = root.join("current/.agents/skills").join(NAMES[0]);
    symlink(&target, &kept).unwrap();
    set_hook(|point, _| match point {
        "before_current" => Err(io::Error::other("injected")),
        _ => Ok(()),
    });
    let err = publish(&root, &skills, None, None, &b)
        .unwrap_err()
        .to_string();
    assert!(
        err.contains("injected") && !err.contains("rollback failed"),
        "{err}"
    );
    assert_eq!(link(&kept), Some(target));
    assert!(NAMES[1..].iter().all(|n| link(&skills.join(n)).is_none()));
    assert_eq!(fs::read_dir(&skills).unwrap().count(), 1);
    assert!(link(&root.join("current")).is_none() && link(&root.join("previous")).is_none());
    assert_eq!(fs::read_dir(&root).unwrap().count(), 3);
    assert!(b.is_dir());
}

#[test]
fn staged_conflict_preserves_unrelated_entry() {
    let (_f, root, skills) = fixture();
    let [a, b] = ["build-a", "build-b"].map(|n| root.join(n));
    set_hook(
        |point, path| match point == "staged" && path.ends_with("current") {
            true => fs::remove_file(path).and_then(|()| symlink("/elsewhere", path)),
            false => Ok(()),
        },
    );
    let err = publish(&root, &skills, Some(&a), None, &b).unwrap_err();
    assert_eq!(err.kind(), ErrorKind::AlreadyExists);
    assert_eq!(
        link(&root.join("current")),
        Some(PathBuf::from("/elsewhere"))
    );
    assert!(link(&root.join("previous")).is_none() && untouched(&root, &skills));
}

#[test]
fn staged_noncanonical_spelling_is_conflict() {
    let (_f, root, skills) = fixture();
    let [a, b] = ["build-a", "build-b"].map(|n| root.join(n));
    let odd = PathBuf::from(format!("{}/./build-a", root.display()));
    assert!(odd == a && odd.as_os_str() != a.as_os_str());
    let spelled = odd.clone();
    set_hook(
        move |point, path| match point == "staged" && path.ends_with("current") {
            true => fs::remove_file(path).and_then(|()| symlink(&spelled, path)),
            false => Ok(()),
        },
    );
    let err = publish(&root, &skills, Some(&a), None, &b).unwrap_err();
    assert_eq!(err.kind(), ErrorKind::AlreadyExists, "{err}");
    let found = link(&root.join("current")).unwrap();
    assert_eq!(found.as_os_str(), odd.as_os_str());
    assert!(link(&root.join("previous")).is_none() && untouched(&root, &skills));
}
