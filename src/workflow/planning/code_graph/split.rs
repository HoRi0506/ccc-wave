use super::{NODES, ROW_MASK};

/// Packs pairwise footprint conflicts and minimum component indices for targets.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_code_split(n: i64, k: i64, a: i64, b: i64, c: i64) -> i64 {
    if !(1..=NODES as i64).contains(&n) || !(1..=n.min(8)).contains(&k) {
        return -1;
    }
    let Some(rows) = super::parse_rows(n as usize, [a, b, c]) else {
        return -1;
    };
    let k = k as usize;
    let reversed = super::transpose(&rows);
    let mut footprints = [0_i64; 8];
    for (target, footprint) in footprints[..k].iter_mut().enumerate() {
        let reachable = super::reach(&reversed, 1_i64 << target);
        *footprint = (1_i64 << target) | (reachable & ROW_MASK) | (reachable >> NODES);
    }

    let mut components = [0_usize, 1, 2, 3, 4, 5, 6, 7];
    let mut result = 0_i64;
    let mut pair = 0;
    for i in 0..k {
        for j in (i + 1)..k {
            if footprints[i] & footprints[j] != 0 {
                result |= 1_i64 << pair;
                let minimum = components[i].min(components[j]);
                let previous = components[i].max(components[j]);
                for component in &mut components[..k] {
                    if *component == previous {
                        *component = minimum;
                    }
                }
            }
            pair += 1;
        }
    }
    for (target, &component) in components[..k].iter().enumerate() {
        result |= (component as i64) << (28 + 3 * target);
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    fn run(n: i64, k: i64, edges: &[(usize, usize)]) -> i64 {
        let mut words = [0_i64; 3];
        for &(from, to) in edges {
            words[from / 4] |= 1_i64 << ((from % 4) * 12 + to);
        }
        ccc_code_split(n, k, words[0], words[1], words[2])
    }

    fn expected(flags: i64, components: &[usize]) -> i64 {
        components
            .iter()
            .enumerate()
            .fold(flags, |packed, (target, &component)| {
                packed | (component as i64) << (28 + 3 * target)
            })
    }

    #[test]
    fn isolated_targets_cover_every_valid_size_and_target_count() {
        for n in 1_i64..=12 {
            for k in 1..=n.min(8) {
                let components: Vec<usize> = (0..k as usize).collect();
                assert_eq!(run(n, k, &[]), expected(0, &components));
            }
        }
    }

    #[test]
    fn footprints_include_self_and_follow_reverse_dependencies() {
        assert_eq!(run(2, 2, &[(0, 1)]), expected(1, &[0, 0]));
        assert_eq!(run(2, 2, &[(1, 0)]), expected(1, &[0, 0]));
        assert_eq!(run(3, 2, &[(0, 2), (1, 2)]), expected(0, &[0, 1]));
        let shared_user = [(4, 2), (2, 0), (4, 3), (3, 1)];
        assert_eq!(run(5, 2, &shared_user), expected(1, &[0, 0]));
        assert_eq!(run(5, 1, &shared_user), 0);
    }

    #[test]
    fn pair_bits_are_consecutive_for_every_target_count() {
        for k in 2..=8 {
            let mut pair = 0;
            for i in 0..k {
                for j in (i + 1)..k {
                    let mut components: Vec<usize> = (0..k).collect();
                    components[j] = i;
                    let edges = [(11, i), (11, j)];
                    assert_eq!(
                        run(12, k as i64, &edges),
                        expected(1_i64 << pair, &components)
                    );
                    pair += 1;
                }
            }
        }
    }

    #[test]
    fn maximum_graph_can_set_all_twenty_eight_pair_flags() {
        let edges: Vec<(usize, usize)> = (0..8).map(|target| (11, target)).collect();
        assert_eq!(run(12, 8, &edges), (1_i64 << 28) - 1);
    }

    #[test]
    fn transitive_conflicts_merge_components_without_adding_pair_flags() {
        let chain = [(4, 0), (4, 1), (5, 1), (5, 2)];
        assert_eq!(run(6, 4, &chain), expected(0b001001, &[0, 0, 0, 3]));
        let merging = [(4, 0), (4, 3), (5, 1), (5, 2), (6, 2), (6, 3)];
        assert_eq!(run(7, 4, &merging), expected(0b101100, &[0, 0, 0, 0]));
    }

    #[test]
    fn cycles_terminate_and_include_all_reverse_reachable_users() {
        let target_cycle = [(0, 1), (1, 2), (2, 0)];
        assert_eq!(run(3, 3, &target_cycle), expected(0b111, &[0, 0, 0]));
        let user_cycle = [(2, 3), (3, 2), (2, 0), (3, 1)];
        assert_eq!(run(4, 2, &user_cycle), expected(1, &[0, 0]));
        assert_eq!(run(3, 2, &[(2, 0), (0, 2)]), expected(0, &[0, 1]));
    }

    #[test]
    fn rejects_invalid_sizes_and_target_counts() {
        for n in [i64::MIN, -1, 0, 13, 64, i64::MAX] {
            assert_eq!(ccc_code_split(n, 1, 0, 0, 0), -1);
        }
        for n in 1..=12 {
            for k in [i64::MIN, -1, 0, n + 1, 9, i64::MAX] {
                assert_eq!(ccc_code_split(n, k, 0, 0, 0), -1);
            }
        }
    }

    #[test]
    fn rejects_signs_and_upper_bits_in_every_word() {
        for invalid in [i64::MIN, -1, 1 << 48, 1 << 62, i64::MAX] {
            for index in 0..3 {
                let mut words = [0_i64; 3];
                words[index] = invalid;
                assert_eq!(ccc_code_split(12, 8, words[0], words[1], words[2]), -1);
            }
        }
    }

    #[test]
    fn rejects_self_edges_unused_rows_and_outside_nodes() {
        for node in 0..12 {
            assert_eq!(run(12, 1, &[(node, node)]), -1);
        }
        for n in 1..12 {
            for outside in n..12 {
                assert_eq!(run(n as i64, 1, &[(outside, 0)]), -1);
                assert_eq!(run(n as i64, 1, &[(0, outside)]), -1);
            }
        }
    }
}
