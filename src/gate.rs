//! Only choose the cache if both time and child CPU improve on the same work.
pub const PAIRS: usize = 7;

#[derive(Clone, Copy, Debug, Default)]
pub struct Sample {
    pub wall: u64,
    pub cpu: u64,
}

fn better(mut stock: [u64; PAIRS], mut cached: [u64; PAIRS]) -> bool {
    stock.sort_unstable();
    cached.sort_unstable();
    let mid = PAIRS / 2;
    stock[mid] > 0
        && u128::from(cached[mid]) * 100 <= u128::from(stock[mid]) * 95
        && cached[PAIRS - 1] <= stock[PAIRS - 1]
}

pub fn choose(stock: [Sample; PAIRS], cached: [Sample; PAIRS]) -> bool {
    let wins = stock
        .iter()
        .zip(&cached)
        .filter(|(a, b)| b.wall < a.wall && b.cpu < a.cpu)
        .count();
    wins >= 5
        && better(stock.map(|s| s.wall), cached.map(|s| s.wall))
        && better(stock.map(|s| s.cpu), cached.map(|s| s.cpu))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn requires_joint_wins() {
        let base = Sample {
            wall: 100,
            cpu: 200,
        };
        let win = Sample { wall: 95, cpu: 190 };
        for mask in 0_u32..(1 << PAIRS) {
            let runs = std::array::from_fn(|i| if (mask >> i) & 1 == 1 { win } else { base });
            assert_eq!(choose([base; PAIRS], runs), mask.count_ones() >= 5);
        }
    }

    #[test]
    fn refuses_small_gains_and_slow_tails() {
        let stock = [Sample {
            wall: 100,
            cpu: 200,
        }; PAIRS];
        for marginal in [Sample { wall: 96, cpu: 100 }, Sample { wall: 50, cpu: 191 }] {
            assert!(!choose(stock, [marginal; PAIRS]));
        }
        let mut fast = [Sample { wall: 50, cpu: 100 }; PAIRS];
        assert!(choose(stock, fast));
        for slow in [
            Sample {
                wall: 101,
                cpu: 100,
            },
            Sample { wall: 50, cpu: 201 },
        ] {
            fast[5] = slow;
            assert!(!choose(stock, fast));
        }
    }

    #[test]
    fn avoids_zero_and_overflow() {
        assert!(!better([0; PAIRS], [0; PAIRS]));
        assert!(!better([u64::MAX; PAIRS], [u64::MAX - 1; PAIRS]));
        assert!(better([u64::MAX; PAIRS], [u64::MAX / 2; PAIRS]));
    }
}
