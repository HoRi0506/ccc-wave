const MAX_COUNT: i64 = 1_000_000_000;

pub fn cost(model: i64, total: i64, cached: i64, output: i64, write: i64, hour: i64) -> i64 {
    if [total, cached, output, write, hour]
        .iter()
        .any(|count| !(0..=MAX_COUNT).contains(count))
        || cached + write > total
        || hour > write
    {
        return -1;
    }

    let (fresh_rate, read_rate, output_rate, write5_rate, write60_rate) = match model {
        1 if hour != 0 => return -1,
        1 if total >= 272_001 => (40, 2, 150, 50, 0),
        1 => (20, 1, 100, 25, 0),
        2 => (40, 2, 200, 50, 80),
        _ => return -1,
    };

    // Counts are bounded above, so every product and their sum fit in i64.
    // Rates already use the ABI's 1e-7 USD unit; no conversion is needed.
    (total - cached - write) * fresh_rate
        + cached * read_rate
        + output * output_rate
        + (write - hour) * write5_rate
        + hour * write60_rate
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exact_rates_and_threshold() {
        assert_eq!(cost(1, 0, 0, 0, 0, 0), 0);
        assert_eq!(cost(1, 272_000, 0, 0, 0, 0), 5_440_000);
        assert_eq!(cost(1, 272_001, 0, 0, 0, 0), 10_880_040);
        assert_eq!(cost(1, 272_001, 1, 1, 1, 0), 10_880_162);
        assert_eq!(cost(1, 100, 20, 10, 30, 0), 2_770);
        assert_eq!(cost(2, 100, 20, 10, 30, 10), 5_840);
        assert_eq!(cost(2, 10, 0, 0, 10, 10), 800);
        assert_eq!(cost(2, 10, 10, 0, 0, 0), 20);
    }

    #[test]
    fn count_boundaries() {
        assert_eq!(
            cost(2, MAX_COUNT, MAX_COUNT, MAX_COUNT, 0, 0),
            202_000_000_000
        );
        assert_eq!(
            cost(2, MAX_COUNT, 0, MAX_COUNT, MAX_COUNT, MAX_COUNT),
            280_000_000_000
        );
        for index in 0..5 {
            for invalid in [-1, MAX_COUNT + 1, i64::MIN, i64::MAX] {
                let mut counts = [0; 5];
                counts[index] = invalid;
                assert_eq!(
                    cost(2, counts[0], counts[1], counts[2], counts[3], counts[4]),
                    -1
                );
            }
        }
    }

    #[test]
    fn rejects_inconsistent_counts_and_models() {
        assert_eq!(cost(2, 10, 6, 0, 5, 0), -1);
        assert_eq!(cost(2, 10, 0, 0, 5, 6), -1);
        assert_eq!(cost(1, 10, 0, 0, 1, 1), -1);
        for model in [i64::MIN, -1, 0, 3, i64::MAX] {
            assert_eq!(cost(model, 0, 0, 0, 0, 0), -1);
        }
    }
}
