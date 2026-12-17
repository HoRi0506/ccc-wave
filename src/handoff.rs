//! Stateless transitions after an action has executed in the Python adapter.
//! Recovery and alias restoration also require Python's unconditional finally.

const START: i64 = 0;
const LOCK_VIEWER: i64 = 1;
const CURRENT_SERVER: i64 = 2;
const IDLE_SAVED: i64 = 3;
const OWNER_STATE: i64 = 4;
const RETIRE: i64 = 5;
const PROBE_OLD: i64 = 6;
const RECOVER_NEW: i64 = 7;
const RESTORE_ALIASES: i64 = 8;
const DONE: i64 = 9;
const DEFER: i64 = 10;
const INVALID: i64 = -1;

/// Return the next action, or -1 for an invalid scalar input.
///
/// `step` is the action just executed; `outcome` is 0 or 1. `count` is
/// the zero-based old-socket probe index (0..=99), or zero for other actions.
/// Start requires success. Terminal actions cannot be executed again.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_handoff(step: i64, outcome: i64, count: i64) -> i64 {
    if !(0..=1).contains(&outcome)
        || (step == PROBE_OLD && !(0..100).contains(&count))
        || (step != PROBE_OLD && count != 0)
    {
        return INVALID;
    }
    if step == PROBE_OLD {
        return if outcome == 1 {
            RECOVER_NEW
        } else if count < 99 {
            PROBE_OLD
        } else {
            DEFER
        };
    }
    let next = match step {
        START if outcome == 1 => LOCK_VIEWER,
        LOCK_VIEWER => CURRENT_SERVER,
        CURRENT_SERVER => IDLE_SAVED,
        IDLE_SAVED => OWNER_STATE,
        OWNER_STATE => RETIRE,
        RETIRE => PROBE_OLD,
        RECOVER_NEW => RESTORE_ALIASES,
        RESTORE_ALIASES => DONE,
        _ => return INVALID,
    };
    if outcome == 1 { next } else { DEFER }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ordered_actions_and_failures() {
        let transitions = [
            (START, LOCK_VIEWER),
            (LOCK_VIEWER, CURRENT_SERVER),
            (CURRENT_SERVER, IDLE_SAVED),
            (IDLE_SAVED, OWNER_STATE),
            (OWNER_STATE, RETIRE),
            (RETIRE, PROBE_OLD),
            (RECOVER_NEW, RESTORE_ALIASES),
            (RESTORE_ALIASES, DONE),
        ];
        for (step, next) in transitions {
            assert_eq!(ccc_handoff(step, 1, 0), next);
            let failure = if step == START { INVALID } else { DEFER };
            assert_eq!(ccc_handoff(step, 0, 0), failure);
        }
    }

    #[test]
    fn only_old_socket_probes_retry() {
        for count in 0..100 {
            assert_eq!(ccc_handoff(PROBE_OLD, 1, count), RECOVER_NEW);
            let next = if count == 99 { DEFER } else { PROBE_OLD };
            assert_eq!(ccc_handoff(PROBE_OLD, 0, count), next);
        }
    }

    #[test]
    fn invalid_inputs_never_authorize_an_action() {
        for step in [i64::MIN, -1, DONE, DEFER, 11, i64::MAX] {
            for outcome in [0, 1] {
                assert_eq!(ccc_handoff(step, outcome, 0), INVALID);
            }
        }
        for step in START..=RESTORE_ALIASES {
            for outcome in [i64::MIN, -1, 2, i64::MAX] {
                assert_eq!(ccc_handoff(step, outcome, 0), INVALID);
            }
            for count in [i64::MIN, -1, 100, i64::MAX] {
                assert_eq!(ccc_handoff(step, 1, count), INVALID);
            }
            if step != PROBE_OLD {
                assert_eq!(ccc_handoff(step, 1, 1), INVALID);
                assert_eq!(ccc_handoff(step, 1, 99), INVALID);
            }
        }
    }
}
