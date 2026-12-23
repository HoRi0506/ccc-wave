fn retained_entries(dir: &std::path::Path) -> usize {
    std::fs::read_dir(dir)
        .unwrap()
        .collect::<std::io::Result<Vec<_>>>()
        .unwrap()
        .len()
}

fn retained_elsewhere(dir: &std::path::Path, event: u8) -> i64 {
    std::thread::scope(|scope| {
        let worker = scope.spawn(|| invoke(dir, FIELDS, event));
        worker.join().unwrap()
    })
}

#[test]
fn retained_probe_is_stateless_and_writes_nothing() {
    let dir = TempDir::new();
    let before = retained_entries(&dir.0);
    assert_eq!(invoke(&dir.0, FIELDS, 249), 659);
    assert_eq!(invoke(&dir.0, FIELDS, 249), 659);
    assert_eq!(invoke(&dir.0, [-1; 5], 249), -1);
    // A probe must not leave an owner behind.
    assert_eq!(invoke(&dir.0, FIELDS, 129), -1);
    assert_eq!(invoke(&dir.0, FIELDS, 251), -1);
    assert_eq!(retained_entries(&dir.0), before);
}

#[test]
fn retained_journal_holds_exclusive_lock_until_release() {
    let dir = TempDir::new();
    assert_eq!(invoke(&dir.0, FIELDS, 250), expected(&[]));
    // Legacy inspect is refused even for the owning thread until release.
    assert_eq!(invoke(&dir.0, FIELDS, 255), -1);
    // Legacy operations open their own handle and must hit the held lock.
    assert_eq!(retained_elsewhere(&dir.0, 255), -1);
    assert_eq!(retained_elsewhere(&dir.0, 1), -1);
    assert_eq!(invoke(&dir.0, FIELDS, 251), 0);
    assert_eq!(invoke(&dir.0, FIELDS, 255), expected(&[]));
    assert_eq!(retained_elsewhere(&dir.0, 255), expected(&[]));
}

#[test]
fn retained_owner_requires_exact_path_and_graph() {
    let dir = TempDir::new();
    let other = TempDir::new();
    assert_eq!(invoke(&dir.0, FIELDS, 250), expected(&[]));
    assert_eq!(invoke(&dir.0, MISMATCH, 129), -1);
    assert_eq!(invoke(&other.0, FIELDS, 129), -1);
    assert_eq!(invoke(&dir.0, MISMATCH, 251), -1);
    assert_eq!(invoke(&other.0, FIELDS, 251), -1);
    // Rejected calls must neither drop the owner nor change its state.
    assert_eq!(retained_elsewhere(&dir.0, 255), -1);
    assert_eq!(invoke(&dir.0, FIELDS, 129), expected(&[1]));
    assert_eq!(invoke(&dir.0, FIELDS, 251), 0);
    assert_eq!(invoke(&dir.0, FIELDS, 255), expected(&[1]));
}

#[test]
fn retained_owner_rejects_other_threads() {
    let dir = TempDir::new();
    assert_eq!(invoke(&dir.0, FIELDS, 250), expected(&[]));
    assert_eq!(retained_elsewhere(&dir.0, 129), -1);
    assert_eq!(retained_elsewhere(&dir.0, 250), -1);
    assert_eq!(retained_elsewhere(&dir.0, 251), -1);
    assert_eq!(invoke(&dir.0, FIELDS, 129), expected(&[1]));
    assert_eq!(invoke(&dir.0, FIELDS, 251), 0);
    assert_eq!(invoke(&dir.0, FIELDS, 255), expected(&[1]));
}

#[test]
fn retained_create_rejects_nesting() {
    let dir = TempDir::new();
    let other = TempDir::new();
    let before = retained_entries(&other.0);
    assert_eq!(invoke(&dir.0, FIELDS, 250), expected(&[]));
    assert_eq!(invoke(&dir.0, FIELDS, 250), -1);
    assert_eq!(invoke(&other.0, FIELDS, 250), -1);
    assert_eq!(retained_entries(&other.0), before);
    // The first owner survives, and its release frees the slot.
    assert_eq!(invoke(&dir.0, FIELDS, 129), expected(&[1]));
    assert_eq!(invoke(&dir.0, FIELDS, 251), 0);
    assert_eq!(invoke(&other.0, FIELDS, 250), expected(&[]));
    assert_eq!(invoke(&other.0, FIELDS, 251), 0);
}

#[test]
fn retained_appends_are_durable_and_reject_invalid_events() {
    let dir = TempDir::new();
    assert_eq!(invoke(&dir.0, FIELDS, 250), expected(&[]));
    // Events 0 and 50 sit just outside the appendable range.
    assert_eq!(invoke(&dir.0, FIELDS, 128), -1);
    assert_eq!(invoke(&dir.0, FIELDS, 178), -1);
    assert_eq!(invoke(&dir.0, FIELDS, 129), expected(&[1]));
    assert_eq!(invoke(&dir.0, FIELDS, 129), -1);
    assert_eq!(invoke(&dir.0, FIELDS, 145), expected(&[1, 17]));
    assert_eq!(invoke(&dir.0, FIELDS, 145), -1);
    assert_eq!(invoke(&dir.0, FIELDS, 251), 0);
    assert_eq!(invoke(&dir.0, FIELDS, 255), expected(&[1, 17]));
}

#[test]
fn retained_release_allows_legacy_reopen_but_not_recreate() {
    let dir = TempDir::new();
    assert_eq!(invoke(&dir.0, FIELDS, 250), expected(&[]));
    assert_eq!(invoke(&dir.0, FIELDS, 129), expected(&[1]));
    assert_eq!(invoke(&dir.0, FIELDS, 251), 0);
    assert_eq!(invoke(&dir.0, FIELDS, 251), -1);
    assert_eq!(invoke(&dir.0, FIELDS, 145), -1);
    assert_eq!(invoke(&dir.0, FIELDS, 255), expected(&[1]));
    assert_eq!(invoke(&dir.0, FIELDS, 250), -1);
    // A failed create must leave the existing journal intact and unlocked.
    assert_eq!(invoke(&dir.0, FIELDS, 17), expected(&[1, 17]));
    assert_eq!(invoke(&dir.0, FIELDS, 255), expected(&[1, 17]));
}
