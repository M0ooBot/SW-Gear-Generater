# Session A on SOLIDWORKS 2024 SP5

On December 1, 2026, the [Session A driver](../../../csharp/m2_session_a.py) built the layout and both printed spur gears through SW-Agent on revision 32.5.0. The two shafts were 60 mm apart. The pinion had 20 teeth and the wheel had 60, both at module 1.5 mm. Each build passed its judgement and subsequent document check.

SW-Agent accepted the three owned documents for a single first-save review in a new scratch folder. The development approval helper confirmed the exact set. The resulting receipt recorded the following dispositions.

| Requested native file | Receipt |
|---|---|
| Layout.sldprt | Saved and verified |
| P.sldprt | Not saved |
| W.sldprt | Not saved |

The host stopped while reading the pinion’s geometry before its native save. It reported `Sketch 'Tooth Space Sketch' includes a spline segment whose live geometry cannot be verified.` The receipt recorded `first-native-save-set`, stage `acting`, and `requestedWriteCompleted=false`. The layout was the only native part file in the folder. The driver stopped there, so this run supplies no native assembly, mate, turn, interference, or assembly-save evidence. [SW-Agent issue #22](https://github.com/M0ooBot/SW-Agent/issues/22)

The isolated host used [SW-Agent 77dc58d](https://github.com/M0ooBot/SW-Agent/commit/77dc58d) and the [extensions SDK at 690c698](https://github.com/M0ooBot/SW-Agent/commit/690c698). Session A needs both an in-memory edit and a first save. SW-Agent’s `modifies-models` service grant covered both operations, and the save set still required its own review. An earlier trial using a `writes-new-files` grant stopped at the first edit before CAD dispatch.
