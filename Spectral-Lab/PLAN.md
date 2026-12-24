# Spectral Lab development plan

**First complete experiment** — Measure a beam with one hammer and two fixed responses, repeat the test on another day, and reconcile the observed peaks and shapes with a pyNastran model. Save enough information to explain any discrepancy without returning to the rig.

[Setup and current capabilities](README.md) · [Analysis core](spectral_lab/impact.py) · [Run files](spectral_lab/storage.py) · [Verification](test_lab.py)

## Build order

| Stage | Deliverable | Evidence to move forward |
| --- | --- | --- |
| 0.1 · Offline preview | Virtual impact, hit review, complex H1, coherence, file replay, hardware inventory and experimental input and FE commands | Numerical and GUI tests, Spectral Edge round trip. Physical and real solver-file checks remain open. |
| 0.2 · Bare-device check | USB-4431 discovery, NI Self-Test, two-second four-input voltage capture, plots and HDF5 export | Validate the driver and verify sample counts and the returned clock rate before attaching sensors. |
| 0.3.0 · Instrumentation and acquisition | Configurable sensor registry, one-channel checkout, synchronous scope, continuous raw recorder | Verify common time base, calibration, headroom, polarity and shutdown. Stress-test disk and UI load and detect discontinuities. |
| 0.3.2 · Impact testing | Live hit checks, recorded review, contact separation, excitation bandwidth and saved decisions | Verify against single and double hits, trigger sweeps, range faults and a physical hammer checkout. |
| 0.3.x · Impact acquisition | Full response windows, decay checks, multiple locations and project replay | Repeat impacts give stable FRFs. Double contacts and overloads remain visible and excluded. Replay reproduces the live estimate. |
| 0.4 · Modal survey | Roving hammer, test geometry, complex FRF matrix, peak picking, damping estimates, shape display and FRF synthesis | Resolve known synthetic modes and then repeat a beam survey. Check reciprocity and residuals before reporting damping. |
| 0.5 · Model correlation | BDF mesh, SOL 103 mode overlays, modal assurance criterion (MAC), frequency pairing, optional SOL 111 accelerance comparison | Signed DOF, coordinate transformations, units, normalization and subcase selection pass reference cases. |
| 0.6 · Shaker monitoring | Passive time, FFT, PSD, RMS, peak and band alarms. Record independently of graphics. Test controller logic in simulation. | Inject disconnects, stale feedback, clipping, delayed reads, overruns, out-of-band response and power interruption. Prove the independent protection path. |
| 0.7+ · Excitation and control | Confirmed hardware only. Characterize AO electrically, then supervised low-level sine characterization, followed by bounded stepped sine. Random control comes later. | Verify limits, physical shutdown, faults, latency, ramps and recovery at each stage. Review the actual plant before increasing energy. |

## How the pieces fit

Keep PyQt6 and pyqtgraph for the desktop, NumPy for the numerical core and HDF5 for interchange with Spectral Edge. The GUI submits requests and displays reduced copies of the data. A separate NI process owns the hardware task and sample counter. A session thread writes full-rate blocks to HDF5 and publishes the latest available display frame. An incomplete recording is marked invalid. The acquisition clock comes from the DAQ. Plot refresh and Python timers cannot establish measurement time or an independent protective trip.

Keep simulated and measured records distinct. The current demo stores engineering-unit traces, one hit per Spectral Edge flight, with time zero at simulated contact. The bare-device command writes volts in its own schema. The next format should preserve immutable input volts plus actual rate, sample indices, UTC start, device ID, channel settings, overload flags, calibration version, test article, boundary condition, head and tip, signed location, reviewer and processing history. Store derived quantities separately so a corrected calibration can be reapplied. Log each station change as a new ensemble.

| Component | Today | Next extension |
| --- | --- | --- |
| `bench.py`, `bench_ui.py`, `ni_windows.py` and `capture.py` | Read-only discovery, explicit self-test, finite acquisition in a separate process, voltage export and replay | Verify the new continuous path on physical inputs |
| `studio.py`, `instruments.py`, `session.py`, `ni_stream.py`, `live.py` and `recording.py` | Channel profiles, simulation, USB input, streaming HDF5, replay, AI0 triggering and spectra | Verify the hardware and build a measured impact ensemble with review and FRFs |
| `impact_review.py` and `impact_ui.py` | Raw AI0 impact decisions, range checks on enabled inputs, review files and CSV | Validate on a mounted article across tip types and operators. Extend response checks beyond 100 ms. |
| `impact.py` | Fixed beam, simulated force QC, ensemble estimator | Configurable windows, measured FRFs and multiple stations |
| `storage.py` | HDF5 run and complex CSV | Raw volts, calibrated views, checksums, provenance, interrupted-write recovery |
| `nastran.py` | Signed translational GRID projection | Coordinate transforms, FE mesh, mode pairing and MAC |
| `__main__.py` and `plots.py` | Native hit table and linked plots | Scope, station navigator, geometry view and alarm history |

## First physical test card

1. **Identify the chain.** Confirm the hammer, both accelerometers, serials, tip and cap masses, leads, connector polarity, permitted current and usable range. Enter sensitivities explicitly. For sensitivity in mV/g, acceleration in g is 1000 times volts divided by sensitivity. For mV/lbf, the same division yields lbf, which must be multiplied by 4.4482216153 to obtain N. Keep raw volts available.
2. **Verify the recorder.** After the [bare-device procedure](README.md#3--commission-the-bare-ni-usb-4431), verify a known safe reference signal on each channel against its source. Use a suitable common reference with excitation off to check gain, polarity and relative phase. Check a calibrated accelerometer with an appropriate reference calibrator and confirm the hammer calibration separately. A finger tap only shows that the channel responds.
3. **Choose a beam.** Record dimensions, material, support, mounting and cable routing. Start with a readily modeled article. A suspended free-free beam is one option. Model that actual support and mass loading, including sensors. Its frequencies will differ from the simply supported simulation.
4. **Map the survey.** Mark 8–12 stations and one positive direction. Fix the two response sensors at nonsymmetric positions away from suspected modal nodes. Strike one station at a time in the documented direction. A roving hammer keeps the installed response mass fixed. Include a station close to each response to check reciprocal paths where practical.
5. **Pilot the record.** Start with a 10–1,000 Hz study band, 12.8 kS/s per channel, 50 ms pretrigger and a 2 s record. These are trial settings. Measure quiet noise, set the trigger above it and review the pretrigger. Try a compliant tip first, inspect force coverage and double hits, then adjust one variable at a time. Never strike a sensor. Check both the sensor limits and the DAQ range.
6. **Check decay and resolution.** For an isolated lightly damped mode, approximate half-power width is 2ζf. A 72 Hz mode at 1% damping spans about 1.44 Hz. A 2 s record gives 0.5 Hz lines, fewer than three intervals across the width. Extend to 4–8 s for damping work and check convergence. Zero padding only interpolates the spectrum. Prefer a full natural decay to an exponential response window. Record and correct for any artificial damping.
7. **Average and repeat.** Aim for five clean hits per station initially. Review clipping, repeat contacts, force bandwidth, noise, tail decay and consistency before accepting each hit. Check coherence near peaks and inspect antiresonances separately. Repeat a reference station at the end and after remounting. Save rejected hits and reasons. Compare within-run scatter with between-run changes before setting tolerances.

## Numerical method and limits

For accepted impact k, let X be the force FFT and Y a responding accelerometer FFT. This version uses the complete rectangular record and a common sample clock for every channel.

```text
H1(f) = sum(Yk conj(Xk)) / sum(|Xk|²)
γ²(f) = |sum(Yk conj(Xk))|² / (sum(|Xk|²) sum(|Yk|²))
```

Average spectra before division. H1 is useful when output noise dominates. Check the force measurement and the noise assumptions before selecting an estimator for a physical test. Coherence is hidden with fewer than two accepted hits. DC and bins below −20 dB relative to peak non-DC ensemble force power are masked. That floor is a demo setting, not a universal pass criterion. It does not establish sensor bandwidth. The hit review plot uses the individual force spectrum. The FRF uses the accepted ensemble.

The demo sums three analytical modal accelerances with sine shapes, unit modal masses, damping fractions 0.012, 0.007 and 0.005, and frequencies of 72, 288 and 648 Hz. It synthesizes responses with a padded frequency grid, adds independent output noise and varies impact force. The QC rule counts separated excursions above 15% of peak. Real hammer ringing and overloads need more discrimination. A displayed peak is a candidate resonance. Closely spaced modes need fitting and a stabilization study.

## pyNastran and correlation

Use the ordered pair **response GRID + signed axis, input GRID + signed axis** as the FRF key. Resolve geometry using GRID CP and output vectors using GRID CD. The preview rejects CD other than zero. Later project local vectors through verified basis transformations at each point, including cylindrical and spherical frames. Keep test and model coordinate registration, length unit, force unit and gravity conversion explicit.

For roving input, assemble a matrix with the fixed sensors as rows and the impact stations as columns. Under linear reciprocal conditions, fitted residues across the roving stations supply spatial information. Two fixed response entries alone can give misleadingly high MAC. Use the full matched DOF set, phase alignment and repeated surveys. Compare frequencies, complex MAC, synthesized FRF residuals and sensitivity to support stiffness and transducer mass. Compare model shape scaling only after the normalization convention is known. For SOL 111, match excitation, damping, quantity and units, and compare the complex response on a common frequency grid.

## Shaker decisions before any drive

A nominal 50 lbf rating is about 222 N. It does not determine an allowable command. Collect the model and manual for both shaker and amplifier, gain, input impedance, force definition and duty, frequency range, current, cooling, displacement convention, velocity, armature mass, payload, fixture limits, mounting, protection contacts and emergency shutdown. Determine whether the unit supports a stinger, a table or both.

| Experiment | AI0 | AI1 | AI2 | AI3 |
| --- | --- | --- | --- | --- |
| Hammer survey | Hammer force | Fixed reference | Second response | Spare |
| Modal shaker through stinger | Inline force at article | Response A | Response B | Armature monitor if appropriate |
| Base excitation | Fixture control acceleration | Article response A | Article response B | Independent check channel if available |

For stinger testing, align the load path and measure transmitted force near the article. Drive voltage cannot substitute for measured force in g/N. For base excitation, verify fixture behavior and use response-to-base transmissibility where appropriate. With two accelerometers, a control channel leaves just one article response. A second DAQ channel shares hardware and cannot provide independent protection against a failed DAQ or host.

The USB-4431 AO is a DC-coupled ±3.5 V peak **signal source** with a 1 kΩ minimum working load. It cannot power the shaker. Confirm amplifier compatibility before connection. Characterize startup, stop, reset, USB loss, clipping, sample clocks, AI/AO delay and phase with the amplifier physically disconnected. The Windows program must never be the only means of stopping the drive.

For sinusoidal motion check peak displacement x = a/(2πf)² and peak velocity v = a/(2πf), using consistent SI peak quantities. Review low-frequency stroke and high-frequency force, payload, amplifier and fixture limits. Provide an independent hardware inhibit and accessible emergency stop, prove their operation with the actual hardware, and require manual rearming after a fault. Reject missing or stale feedback, sensor faults, excess response, command saturation and overruns. Measure worst-case trip time including buffered data. If deterministic protection is required, assign it to suitable independent hardware or a dedicated controller.

## Verification record and sources

The 0.3.0 desktop adds Instrumentation and Acquisition. A two-minute synthetic run at 12.8 kS/s per input reproduced 6,144,000 raw samples and their timestamps through the Spectral Edge reader. The detector found 60 impact events including 15 deliberate double contacts. The continuous path has replayed a measured four-channel v0.2.1 voltage check. Passive AI2 monitoring displayed 197,120 samples at 12.8 kS/s on the USB-4431. The first powered check stopped on an AI2 open-circuit report before any block reached the display. Version 0.3.1 separates this fault from the final IEPE shutdown readback. Simulated tests cover an open input with successful or failed shutdown. Verify the physical signal chain and independently check shutdown before closing this milestone. See the [workspace procedure](README.md#first-session).

The replacement cable allowed a powered AI2 recording. The separate powered AI0 hammer checkout now serves as an optional local regression in [test_impact_review.py](test_impact_review.py). The first of six hits contains a second pulse around 14% of the primary, 59 ms later. Repeat the review with 0.030, 0.100 and 0.200 V triggers. Five strikes should pass throughout. The low trigger also exposes a one-sample spike. The high trigger exceeds the second pulse amplitude. The next experiment needs synchronous force and mounted response, plus a decay window sized for the specimen.

Run `python -m unittest -v` from this folder. To include the optional interoperability test, make the Spectral Edge repository importable on `PYTHONPATH`. Installing pyNastran enables the punch-file test. No test creates a real NI task.

The initial Windows run passed 17 checks with one optional pyNastran file test skipped. The HDF5 reader in Spectral Edge also returned all 54 simulated traces from three six-hit runs with matching samples, time origin and rate.

Version 0.2 adds [hardware workflow tests](test_hardware.py) with a simulated C library and desktop controls. They cover identity checks, passive configuration readback, data layout, error handling, task release and saving. Separately, a physical USB-4431 passed NI MAX Self-Test and individual open-input voltage reads on AI0 through AI3 at 12.8 kS/s with IEPE off. Those sequential NI MAX reads do not validate simultaneous timing, sensitivity, sensor wiring or calibration.

Version 0.2.1 passed the physical four-channel transfer check in one AI task on the USB-4431. Spectral Edge read all 25,600 samples per channel and matching time vectors from the exported HDF5 file. The open inputs exhibited different startup transients. Version 0.2.2 adds a post-commit settling countdown and the ability to replay the original file, zoom to the last 100 ms and compare mean and mean-removed RMS. Replay has been tested with the physical recording. A second physical capture with the wait enabled and a later common-source check are still pending.

- [Siemens on impact testing](https://community.sw.siemens.com/articles/en_US/Knowledge/simcenter-testlab-impact-testing) and [FRF estimators and coherence](https://community.sw.siemens.com/articles/en_US/Knowledge/what-is-a-frequency-response-function-frf)
- [PCB on impact hammers and tips](https://www.pcb.com/sensors-for-test-measurement/impact-hammers)
- [The Modal Shop on excitation and amplifier selection](https://www.modalshop.com/docs/themodalshoplibraries/filelibrary/modal-testing-excitation-guidelines-sv13.pdf) and [stinger installation](https://www.modalshop.com/docs/themodalshoplibraries/filelibrary/modal-excitation-tutorial.pdf)
- [HBK on shaker control strategy](https://www.hbkworld.com/en/knowledge/resource-center/articles/strategies-for-shaker-systems) and [Unholtz-Dickie on independent overtest monitoring](https://www.udco.com/products/instrumentation/am-123-vibration-monitor-limiter/)
- [NI electrical specifications](https://docs-be.ni.com/bundle/usb-443x-seri/raw/resource/enus/372485e.pdf) and [pyNastran OP2 reference](https://pynastran-git.readthedocs.io/en/1.4/quick_start/op2_demo.html)
