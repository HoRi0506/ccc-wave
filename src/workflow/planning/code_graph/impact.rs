#[path = "split.rs"]
mod split;

const NODES: usize = 12;
const ROWS_PER_WORD: usize = 4;
const ROW_MASK: i64 = (1 << NODES) - 1;
const WORD_MASK: i64 = (1 << (NODES * ROWS_PER_WORD)) - 1;

type Rows = [i64; NODES];

/// Unpacks dependency rows, rejecting self edges, unused rows and nodes outside `n`.
fn parse_rows(n: usize, words: [i64; 3]) -> Option<Rows> {
    if words.iter().any(|word| !(0..=WORD_MASK).contains(word)) {
        return None;
    }
    let nodes = (1_i64 << n) - 1;
    let mut rows = [0; NODES];
    for (node, row) in rows.iter_mut().enumerate() {
        let shift = (node % ROWS_PER_WORD) * NODES;
        let edges = (words[node / ROWS_PER_WORD] >> shift) & ROW_MASK;
        let allowed = if node < n { nodes & !(1 << node) } else { 0 };
        if edges & !allowed != 0 {
            return None;
        }
        *row = edges;
    }
    Some(rows)
}

fn transpose(rows: &Rows) -> Rows {
    let mut reversed = [0; NODES];
    for (node, row) in rows.iter().enumerate() {
        for (target, dependents) in reversed.iter_mut().enumerate() {
            *dependents |= ((row >> target) & 1) << node;
        }
    }
    reversed
}

fn neighbors(rows: &Rows, frontier: i64) -> i64 {
    let mut found = 0;
    for (node, row) in rows.iter().enumerate() {
        if (frontier >> node) & 1 == 1 {
            found |= row;
        }
    }
    found
}

/// Returns the direct mask in the low 12 bits and the indirect-only mask above it.
fn reach(rows: &Rows, roots: i64) -> i64 {
    let direct = neighbors(rows, roots) & !roots;
    let mut seen = roots | direct;
    let mut frontier = direct;
    while frontier != 0 {
        frontier = neighbors(rows, frontier) & !seen;
        seen |= frontier;
    }
    let indirect = seen & !(roots | direct);
    direct | (indirect << NODES)
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_code_impact(n: i64, roots: i64, a: i64, b: i64, c: i64) -> i64 {
    if !(1..=NODES as i64).contains(&n) || !(1..1_i64 << n).contains(&roots) {
        return -1;
    }
    let Some(rows) = parse_rows(n as usize, [a, b, c]) else {
        return -1;
    };
    reach(&rows, roots) | (reach(&transpose(&rows), roots) << (2 * NODES))
}

#[cfg(test)]
mod tests {
    use super::*;

    const CHAIN: [(usize, usize); 3] = [(0, 1), (1, 2), (2, 3)];

    fn run(n: i64, roots: i64, edges: &[(usize, usize)]) -> i64 {
        let mut words = [0_i64; 3];
        for &(from, to) in edges {
            words[from / 4] |= 1 << ((from % 4) * 12 + to);
        }
        ccc_code_impact(n, roots, words[0], words[1], words[2])
    }

    fn check(n: i64, roots: i64, edges: &[(usize, usize)], masks: [i64; 4]) {
        let expected = masks[0] | masks[1] << 12 | masks[2] << 24 | masks[3] << 36;
        assert_eq!(run(n, roots, edges), expected);
    }

    #[test]
    fn isolated_nodes_have_no_impact() {
        for n in 1..=12 {
            check(n, 1, &[], [0; 4]);
            check(n, (1 << n) - 1, &[], [0; 4]);
        }
    }

    #[test]
    fn chains_split_direct_and_indirect_in_both_directions() {
        check(4, 0b0001, &CHAIN, [0b0010, 0b1100, 0, 0]);
        check(4, 0b0010, &CHAIN, [0b0100, 0b1000, 0b0001, 0]);
        check(4, 0b0100, &CHAIN, [0b1000, 0, 0b0010, 0b0001]);
        check(4, 0b1000, &CHAIN, [0, 0, 0b0100, 0b0011]);
    }

    #[test]
    fn diamonds_and_shortcuts_use_shortest_hop() {
        let diamond = [(0, 1), (0, 2), (1, 3), (2, 3)];
        check(4, 0b0001, &diamond, [0b0110, 0b1000, 0, 0]);
        check(4, 0b1000, &diamond, [0, 0, 0b0110, 0b0001]);
        let shortcut = [(0, 1), (0, 2), (1, 2)];
        check(3, 0b001, &shortcut, [0b110, 0, 0, 0]);
        check(3, 0b100, &shortcut, [0, 0, 0b011, 0]);
    }

    #[test]
    fn multiple_roots_are_merged_and_excluded() {
        check(4, 0b0101, &CHAIN, [0b1010, 0, 0b0010, 0]);
        check(4, 0b0011, &CHAIN, [0b0100, 0b1000, 0, 0]);
        check(4, 0b1001, &CHAIN, [0b0010, 0b0100, 0b0100, 0b0010]);
        check(4, 0b1111, &CHAIN, [0; 4]);
    }

    #[test]
    fn cycles_terminate_without_reporting_roots() {
        check(2, 0b01, &[(0, 1), (1, 0)], [0b10, 0, 0b10, 0]);
        let cycle = [(0, 1), (1, 2), (2, 0)];
        check(3, 0b001, &cycle, [0b010, 0b100, 0b100, 0b010]);
        check(3, 0b011, &cycle, [0b100, 0, 0b100, 0]);
        let downstream = [(0, 1), (1, 2), (2, 1)];
        check(3, 0b001, &downstream, [0b010, 0b100, 0, 0]);
    }

    #[test]
    fn node_eleven_works_in_both_directions() {
        check(12, 1 << 11, &[(11, 0)], [1, 0, 0, 0]);
        check(12, 1, &[(11, 0)], [0, 0, 1 << 11, 0]);
        check(12, 1, &[(0, 11)], [1 << 11, 0, 0, 0]);
        check(12, 1, &[(11, 5), (5, 0)], [0, 0, 1 << 5, 1 << 11]);
        let mut chain = [(0, 0); 11];
        for (node, edge) in chain.iter_mut().enumerate() {
            *edge = (node, node + 1);
        }
        check(12, 1, &chain, [0b10, 0xffc, 0, 0]);
        check(12, 1 << 11, &chain, [0, 0, 0x400, 0x3ff]);
    }

    #[test]
    fn rejects_invalid_sizes_and_roots() {
        for n in [i64::MIN, -1, 0, 13, 64, i64::MAX] {
            assert_eq!(ccc_code_impact(n, 1, 0, 0, 0), -1);
        }
        for n in 1..=12 {
            for roots in [i64::MIN, -1, 0, 1 << n, i64::MAX] {
                assert_eq!(ccc_code_impact(n, roots, 0, 0, 0), -1);
            }
        }
    }

    #[test]
    fn rejects_signs_and_upper_bits_in_each_word() {
        for word in [i64::MIN, -1, 1 << 48, 1 << 62, i64::MAX] {
            assert_eq!(ccc_code_impact(12, 1, word, 0, 0), -1);
            assert_eq!(ccc_code_impact(12, 1, 0, word, 0), -1);
            assert_eq!(ccc_code_impact(12, 1, 0, 0, word), -1);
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
