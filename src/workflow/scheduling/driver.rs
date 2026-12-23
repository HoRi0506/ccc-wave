use super::Execution;

type Callback = extern "C" fn(i64, i64) -> i64;

fn stopped(state: &Execution) -> bool {
    state.failed || state.cancelled || state.interrupted
}

fn persist_event(state: &mut Execution, callback: Callback, event: u8) -> Option<()> {
    if callback(2, i64::from(event)) != 0 {
        return None;
    }
    state.apply(event)
}

fn wait_batch(state: &mut Execution, callback: Callback, mode: i64) -> Option<()> {
    let result = callback(4, mode);
    if !(0..=0xffff).contains(&result) {
        return None;
    }
    if result == 0 {
        // Review notifications are permitted only while submissions remain active.
        return if mode == 2 { None } else { Some(()) };
    }

    let successes = result & 0xff;
    let failures = (result >> 8) & 0xff;
    if successes & failures != 0 || (successes | failures) & !state.busy != 0 {
        return None;
    }

    // Validate the entire batch before publishing any of its events.
    for lane in 1..=state.n {
        let bit = 1_i64 << (lane - 1) as u32;
        let event = if successes & bit != 0 {
            (16 + lane) as u8
        } else if failures & bit != 0 {
            (32 + lane) as u8
        } else {
            continue;
        };
        persist_event(state, callback, event)?;
    }
    if state.failed && !state.cancelled {
        persist_event(state, callback, 48)?;
    }
    Some(())
}

fn drive(mut state: Execution, callback: Callback) -> Option<i64> {
    if callback(2, 0) != 0 {
        return None;
    }

    loop {
        if stopped(&state) {
            if state.busy == 0 {
                return state.encoded();
            }
            wait_batch(&mut state, callback, 2)?;
            continue;
        }

        match callback(0, 0) {
            0 => {}
            1 => {
                persist_event(&mut state, callback, 48)?;
                continue;
            }
            _ => return None,
        }

        let mut mode = 0;
        loop {
            let lane = state.next()?;
            if lane == 0 {
                break;
            }
            match callback(1, lane) {
                0 => {
                    persist_event(&mut state, callback, lane as u8)?;
                    if callback(3, lane) != 0 {
                        return None;
                    }
                }
                1 => {
                    if state.busy == 0 {
                        return None;
                    }
                    mode = 1;
                    break;
                }
                2 => {
                    persist_event(&mut state, callback, 48)?;
                    break;
                }
                3 => {
                    persist_event(&mut state, callback, 49)?;
                    break;
                }
                _ => return None,
            }
        }

        if stopped(&state) {
            continue;
        }
        if state.busy == 0 {
            return state.encoded();
        }
        wait_batch(&mut state, callback, mode)?;
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_queue_drive(
    n: i64,
    lo: i64,
    hi: i64,
    accepted: i64,
    limit: i64,
    cb: Option<extern "C" fn(i64, i64) -> i64>,
) -> i64 {
    let Some(state) = Execution::new(n, lo, hi, accepted, limit) else {
        return -1;
    };
    let Some(callback) = cb else {
        return -1;
    };
    drive(state, callback).unwrap_or(-1)
}
