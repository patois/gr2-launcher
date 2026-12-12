# Parameter steps and encoder response

Inspection on 2026-12-12 found several integration paths. These observations
come from the checked integration sources, not a claim that every instrument
or upstream parameter has been physically validated.

| Port / integration | Observed value domain | Consequence |
| --- | --- | --- |
| Audio Station | Continuous application-owned values, including logarithmic sweep time | Define fine increments in each parameter's stored units; no native integer grid exists. |
| JC303 and OB-Xd | JUCE ranged parameters; native readback and residuals retained in `target/GR2Controls.h` | Export/inspect each native range and interval before switching adapters to native-step motion. A normalized percentage alone cannot guarantee one native step. |
| Monique | Bridge exports per-parameter step counts; `step` and `adjust` are separate commands | The adapter already treats small discrete domains separately; larger step counts need explicit review too. |
| OpenRB-338 | The Rust panel integration uses integer knob/fader domains around 0..1000/999, with fractional travel retained | A two-percent normalized detent can traverse about twenty integer values before acceleration. Native integer increments need their own policy. |
| Vitalium, Surge XT and SunVox | Shared `MidiCCResponse` currently converts normalized travel to 7-bit CC | Each CC has 128 values. Direct plugin controls may have finer resolution than the MIDI route exposes. Native-step behavior cannot promise sub-CC resolution without changing that route. |
| Dragonfly Reverb | Normalized Python requests reach a C++ bridge with parameter bounds and discrete metadata | Discrete choices and continuous effect parameters need separate increments in their adapter. |
| ArtyFX | The C++ bridge already separates raw discrete counts from normalized continuous travel | Preserve discrete counts; review LV2 ranges and scale points before changing continuous increments. |
| Pianoteq | RPC model values with shared normalized travel; some actions use MIDI CC | Inspect RPC parameter metadata and ranges; MIDI resolution still applies where MIDI is used. |
| PaulXStretch and SooperLooper | Local per-parameter increments; parts of the mapping do not use the shared response | Changing the shared Python file cannot update these mappings by itself. |
| FM-1 integration | Operator navigation emits native key events | Menu selection must stay discrete; it is not a continuous-parameter acceleration path. |
| RaffoSynth | The application model has explicit limits and separates integer choices from continuous values | Preserve integer units; its continuous adapters still use the legacy shared profiles. |
| GrainBrick | Configurable encoder-to-action bindings and a quadrature/action queue are present in its panel integration | Those action bindings are a separate route; do not assume the shared continuous-response file controls them. |

## Decision

Do not change existing adapters by replacing one global percentage with another.
The shared API-2 `Acceleration` contract remains compatible. The optional
`StepResponse` capability (`STEP_API_VERSION = 2`) provides a separate policy:

- A stepped parameter supplies its native step and range. Without acceleration,
  each detent advances one step. With acceleration, `values()` emits every legal
  intermediate step in order; an adapter must consume the entire sequence.
- Continuous parameters supply fine increments in their own units. They have no
  smallest native quantum. The accelerated path emits one ordered target per
  actual hardware detent, including coalesced counts, using the canonical speed
  curve. Fast travel defaults to 2% of that parameter's range per detent.
- Acceleration is explicitly opt-in. The existing API-2 speed curve builds over
  100 ms and responds to original event timestamps. It scales between the fine
  base increment and the configured fast travel, rather than dropping input.
- Shift disables acceleration. For stepped parameters it accumulates half-detents
  and emits only legal full steps. Mode changes, reversal, external edits and
  clamping clear incompatible remainder/speed state.
- Touch, reset and focus/page changes reset response state. Discrete browser,
  pattern and instrument navigation stays outside continuous acceleration.
- No deferred movement is queued after a turn. A display can still omit
  intermediate frames during fast input; that does not represent lost detents.
- `adjust()` returns the final absolute target for integrations that support it;
  adapters requiring all intermediate discrete updates must use `values()`.

Audio Station adopts this opt-in path first. Its fallback contains the complete
licensed shared implementation, so older launchers remain compatible. Other
ports retain their existing behavior until their native parameter metadata,
adapters, fallback copies and meaningful regression checks are migrated. Native
bridges require source rebuilds where their protocol changes. Physical feel and
both directions must be checked per application; this audit is not that check.
