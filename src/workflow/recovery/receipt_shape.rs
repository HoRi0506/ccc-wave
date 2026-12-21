/// Classify structure only; success does not validate values or authorize work.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_receipt_shape(kind: i64, fields: i64, ordered: i64) -> i64 {
    if !(0..=2).contains(&kind) || !(0..=31).contains(&fields) || !(0..=1).contains(&ordered) {
        return -1;
    }
    match kind {
        0 => 1,
        1 => 2,
        _ => {
            let required = if ordered == 1 { 31 } else { 15 };
            if fields & required == required { 0 } else { 3 }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_valid_combination_classifies_structure() {
        for kind in 0..=2 {
            for fields in 0..=31 {
                for ordered in 0..=1 {
                    let complete = [1, 2, 4, 8].iter().all(|&bit| fields & bit != 0)
                        && (ordered == 0 || fields & 16 != 0);
                    let expected = match kind {
                        0 => 1,
                        1 => 2,
                        _ if complete => 0,
                        _ => 3,
                    };
                    assert_eq!(
                        ccc_receipt_shape(kind, fields, ordered),
                        expected,
                        "kind={kind}, fields={fields}, ordered={ordered}"
                    );
                }
            }
        }
    }

    #[test]
    fn invalid_arguments_take_priority_including_combined_extremes() {
        for kind in [i64::MIN, -1, 0, 1, 2, 3, i64::MAX] {
            for fields in (0..=31).chain([i64::MIN, -1, 32, i64::MAX]) {
                for ordered in [i64::MIN, -1, 0, 1, 2, i64::MAX] {
                    if (0..=2).contains(&kind)
                        && (0..=31).contains(&fields)
                        && (0..=1).contains(&ordered)
                    {
                        continue;
                    }
                    assert_eq!(
                        ccc_receipt_shape(kind, fields, ordered),
                        -1,
                        "kind={kind}, fields={fields}, ordered={ordered}"
                    );
                }
            }
        }
    }
}
