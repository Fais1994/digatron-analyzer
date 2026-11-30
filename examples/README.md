# Demo data (fully synthetic)

`demo_random_cycles_part1.xlsx` + `demo_random_cycles_part2.xlsx` are **simulated** Digatron-format exports. They contain no real measurement data. Open both together to see a long test split over two files merged into one.

They hold 6 cycles of rest → CC-CV charge → rest → CC discharge, with randomised currents and rest times, sensor noise and slow capacity fade. They also include:

- a circuit **interrupt** partway through one discharge;
- a **thermal run-up** on Temperature 2 in the last cycle, which triggers dT/dt and high-temperature flags.

To regenerate them, or make others with a different seed:

```bash
python tests/make_sample.py examples --random --seed 7 --cycles 6 --split 2 --name demo_random_cycles
```
