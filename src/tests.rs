use super::*;

#[test]
fn exported_abi_delegates() {
    assert_eq!(ccc_version(), 1);
    #[cfg(unix)]
    assert_eq!(ccc_group_exists(1), -1);
    assert_eq!(ccc_child_grace(1, 1, 1, 0), 10);
    assert_eq!(ccc_exit_register(-2, 2, 1), -1);
    assert_eq!(ccc_exit_release(0), -1);
    assert_eq!(ccc_exit_wait(-2, -1, -1), -1);
    assert_eq!(ccc_exit_many(-2, 2, 3, 4, -1, -1, -1, -1, -1), -1);
    assert_eq!(ccc_cost(1, 1, 0, 0, 0, 0), 20);
    assert_eq!(ccc_setup_checks(1, 1, 1, 7, 7), 3);
    assert_eq!(ccc_setup_checks(1, 1, 1, 7, 5), 1);
    assert_eq!(ccc_setup_checks(1, 1, 0, 7, 7), 0);
    assert_eq!(ccc_setup_checks(1, 1, 1, 8, 7), -1);
    assert_eq!(ccc_setup_ready(1, 1, 1, 1), 0);
    assert_eq!(ccc_setup_ready(1, 1, 1, 2), 0);
    assert_eq!(ccc_setup_ready(1, 1, 0, 1), 1);
    assert_eq!(ccc_setup_ready(1, 1, 1, 3), 1);
    assert_eq!(ccc_cache(1, 0, -2), 2);
    assert_eq!(ccc_state(7), 4);
    assert_eq!(ccc_viewer_busy(1, 0, 1), 1);
    assert_eq!(ccc_viewer_busy(0, 1, 1), 0);
    assert_eq!(ccc_viewer_busy(1, -1, 0), -1);
    let row = [1, 2, 0, 0];
    // SAFETY: The array contains one complete initialized row.
    assert_eq!(unsafe { ccc_sum(1, 1, row.as_ptr()) }, 2);
    let packed = b"00000000000000010000000000000001";
    // SAFETY: The array holds exactly two packed 16-byte aliases.
    assert_eq!(unsafe { ccc_session_listing(packed.as_ptr(), 32, 1, 0) }, 1);
    // SAFETY: A null pointer is rejected before any read.
    assert_eq!(
        unsafe { ccc_session_listing(std::ptr::null(), 16, 0, 0) },
        -1
    );
}
