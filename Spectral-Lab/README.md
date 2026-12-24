# Spectral Lab

**v0.3.2 · Windows desktop preview · 23 December 2026**

Double-click **run.bat** and choose **Impact testing** to review hammer strikes in a completed recording. Use **Instrumentation** to configure inputs and **Acquisition** to monitor or record. The default source is a simulation. No hardware starts on launch. **Impact demo** opens the separate simulated FRF workbench.

[Impact testing walkthrough](#impact-testing) · [Workspace preview with a simulated rebound](examples/impact-preview.png)

**First time commissioning the bare DAQ?** Close the NI MAX test panels, leave only USB connected and double-click **hardware.bat**. Select the USB-4431, confirm the empty jacks, run **Self-Test**, then choose **Capture 2 seconds**. The hardware screen uses the Windows driver directly. It needs the same desktop Python packages as the simulator and no extra Python driver package.

Start with an impact test. The first engineering goal is to reproduce a beam's modes with a hammer, compare them with SOL 103, and reopen every impact in [Spectral Edge](https://github.com/ajordan510/spectral-edge). Shaker monitoring and control come later. See the [development and verification plan](PLAN.md).

| Available now | Status |
| --- | --- |
| Native PyQt6 workbench | Offline beam simulation. No driver or sign-in needed. |
| Instrumentation | Four channel assignments, reusable JSON profiles, sensor identification, calibration, coupling and GRID directions. |
| Acquisition | Simulation, real-time file replay and a USB-4431 input path. Stacked traces, RMS, peak, rolling spectra, AI0 triggers and raw HDF5 recording. |
| Impact testing | Automatic live decisions, recorded strike review, manual overrides, secondary peak timing, pulse width, spectral coverage and export. |
| Frequency response in Impact demo | Simulated complex H1 accelerance, wrapped phase, coherence, linked cursor and CSV export. |
| HDF5 | Save and replay simulated runs. Read individual impacts with Spectral Edge. |
| Hardware check | Read-only inventory on opening. Explicit NI Self-Test and input acquisition on a physical USB-4431. |
| Voltage record | Four simultaneous AC voltage inputs, excitation off, optional 30 s settling, two-second capture, HDF5 replay and Spectral Edge export. |
| pyNastran | Experimental command to map GRID locations and project real SOL 103 modes. Array mapping tested. Real file checks pending. |

**Impact testing** works with measured and simulated voltage records. A hammer-only capture can establish the input pulse and relative excitation bandwidth. Measuring an FRF requires simultaneous response data, calibration and a record long enough for the response to decay. Leave AO and the amplifier disconnected. There is no analog output, shaker control or safety interlock.

## Impact testing

1. Select **Impact testing**. The first visit opens the latest completed AI0 capture from this session, falling back to a local `hammer-checkout-01.h5` if present. **Open** reads a continuous HDF5 recording or a saved review. To try a synthetic double, record at least six seconds of the Medium simulation, stop, then use **Last capture** and select hit 03.
2. Use the arrow keys or click a row. Inspect **Contacts**, **Main peak**, **Second peak** or **Full window**. Select another recorded channel for its simultaneous voltage trace. The lower plot always shows the AI0 spectrum against the pointwise median of accepted hits. The left summary reports the median of their individual −10 dB frequencies.
3. Adjust the three acceptance limits to rescore the strikes and set the next acquisition's rules. **Trigger** independently rescans AI0 at a new voltage and resets manual decisions. It retains the recorded pretrigger and holdoff. Acquisition shows running automatic counts and the latest result. Stop recording to review individual decisions.
4. **Accept** or **Reject** pins a manual decision through limit changes. An asterisk marks it. **Auto** restores the rule result. The reasons remain visible. A hard fault requires a repeat strike. Rejected voltages stay in the original record and stay out of the median.
5. **Save review** writes a new `.review.json` alongside the original. **Open** verifies the recording hash and trigger samples, reruns the checks, then restores the manual decisions. **Export CSV** lists all candidates with measurements, limits, automatic and final decisions. Neither action modifies the original.

### Starting criteria

These settings are provisional for the hammer checkout. Revisit them with each tip, specimen, force range and target band. The first three checks are editable.

| Check | Default | What causes rejection |
| --- | --- | --- |
| Minimum peak | 0.200 V | First absolute AI0 peak above the quiet baseline is too small. The trigger separately defaults to 0.100 V. |
| Second contact | 10% | A separate pulse reaches the specified fraction of the first peak. The peaks must be at least 2 ms apart within the 100 ms capture after triggering. |
| Excitation band | 500 Hz | Magnitude first falls to −10 dB below the target frequency. Set the target to zero to disable this check. |
| Range | 9.90 V | Any enabled input reaches this absolute level within the review window. Hard fault. |
| Pulse | 1.5 samples | An unresolved spike, missing pulse or incomplete half-height width. Hard fault. |
| Background | 10× RMS | Peak is at most ten times the pretrigger standard deviation, or earlier activity contaminates the quiet interval. |

The detector replays raw samples through the acquisition trigger. It ignores the saved possible-double flags. It estimates the baseline before the rising edge, rectifies either polarity and looks for separate pulses after a quiet gap of about 0.2 ms. A secondary pulse needs at least two active samples and a peak of at least 10 mV and six times the noise estimate. It can be below the acquisition threshold. Ringing can mimic a rebound. Closely spaced contacts, contacts after 100 ms and hits suppressed by holdoff need independent inspection.

The spectrum uses the pretrigger and 100 ms after the trigger, pretrigger mean subtraction, a rectangular window and peak normalization excluding DC. The crossing is interpolated in dB. This estimates input coverage for the tested combination of tip, target and strike. Separate different setups into separate recordings. A range check on the DAQ cannot establish sensor headroom.

## First session

1. In **Instrumentation**, check AI0 and AI1. Keep both on AC in volts and leave the other inputs unchecked. Choose **Go to acquisition**. The initial preview contains one synthetic hammer pulse.
2. Select AI1 under **View channel**. Inspect the PSD for the simulated 72, 288 and 648 Hz modes. Select **Start monitor**. The third pulse in each group of four is a deliberate double hit. Under **Latest impact** the plot holds the most recent triggered waveform.
3. Switch back to AI0 and select **Hit spectrum**. Compare a soft and a hard virtual tip in separate sessions. The relative magnitude is in dB from the strongest non-DC bin. This force spectrum alone cannot give an FRF.
4. Choose **Record HDF5** for a new file. Recording can begin from idle or at the next full block while monitoring. Press **Stop** to finalize the recording and stop the stream. A completed simulation is explicitly labeled as simulated.
5. Choose **Replay** and **Open & replay**. Play a completed continuous recording or a two-second voltage check. Replay uses the stored profile with no device task. Open-input files always display volts with triggering off. For other files trigger markers on screen are recalculated using the current threshold, pretrigger and holdoff. The stored event list is preserved.

### Instrumentation

The checkboxes select channels for display and recording. The hardware task samples AI0–AI3 together and sets excluded inputs to AC with excitation off. A new session freezes its settings until stopped. **Save profile** writes a new `.slab.json` file. **Open profile** restores sensor assignments with IEPE disarmed. Each hardware start requires confirmation of the specific requested inputs.

Use **V** until a sensitivity is known. Enter calibration in mV/N or mV/lbf to display N, mV/g for g, or mV/(m/s²) for m/s². Enter the signed test direction and Nastran GRID as metadata. Direction does not reverse the signal. Record the exact tip, cap, extender, mount and calibration reference in **Configuration**. No nominal sensitivity is applied automatically.

### Reading the displays

- **Stacked inputs** normalizes each input to its own absolute peak in the visible time span. Use **Time history** to compare actual engineering magnitudes. **Show raw volts** bypasses scaling. The meters cover the most recent second or the available shorter interval. RMS includes the mean. Range is peak absolute volts divided by 10 V. A 99% range flag latches until a new session. A constant full second is flagged as flat.
- **PSD** and **FFT RMS** use a periodic Hann window, segment mean removal and 50% overlap. Δf sets segment length. The display reports frames used versus requested, with linear power averaging. PSD is one-sided power per Hz. FFT RMS is amplitude-corrected for a bin-centered sinusoid. The rolling spectrum uses the recent time history even when the upper plot shows a triggered impact.
- **Detect impacts on AI0** uses absolute raw voltage and rearms below 40% of the threshold. It requires a complete pretrigger and 100 ms of post-trigger data. The file keeps a coarse possible-double flag from threshold recrossings for compatibility. Both live and review decisions use the pulse checks above. New triggered captures store the limits in `impact_rules`. Opening an older HDF5 uses the starting criteria. Use the continuous voltages for full decay analysis.
- The DAQ worker reads 1,280 samples per channel at a time. The recorder writes every accepted block independently of plot refresh. A driver interruption, non-finite block or sample-index gap stops the session. Open, overcurrent and overload checks depend on driver support. An unavailable check is shown explicitly. These checks do not measure sensor bias or provide independent protection.

### First physical run

1. Complete section 3, then close NI MAX test panels and hardware check. Leave all BNCs empty for the first continuous test. Select **USB-4431**, **Scan NI**, verify the device and choose **Start monitor** with IEPE off. After the AC settling countdown, try a short recording and stop. Verify that the file replays before connecting sensors.
2. Review section 4 before connecting a sensor. A BNC connector establishes mechanical fit only. Confirm the exact sensor, wiring, allowed current and compliance, and whether the lead contains a powered conditioner. For the first hammer check, enable just AI0 and leave scaling at V. Do not infer 086B02 electrical specifications or sensitivity from the newer 086C02.
3. Select **AC + IEPE** only for a verified compatible sensor needing DAQ power. The live start dialog lists affected inputs and requires an explicit 2.1 mA selection. Where any channel uses AC, the worker waits 30 seconds after commit. Stop before changing cables. [NI explains why clearing the task can leave current enabled](https://knowledge.ni.com/KnowledgeArticleDetails?id=kA03q000000kPGTCA2&l=en-US). The worker checks the zero-current configuration before enabling IEPE and commits it again at shutdown. Driver readback is a configuration check. If the process crashes or shutdown is uncertain, leave wiring in place and independently confirm excitation is off before changing connections.

### If NI reports an IEPE open circuit

An open indication means that the [USB-4431 IEPE detector](https://docs-be.ni.com/bundle/usb-443x-seri/raw/resource/enus/372485e.pdf#page=5) crossed its 19.5 V upper threshold. A disconnected or poorly seated connector, a broken cable, or a sensor fault can cause this. An AC trace cannot measure the DC bias. Spectral Lab stops the run and rejects the flagged block, including when this happens on the first read.

1. Leave signal leads in place until the run stops. If shutdown is unconfirmed, treat the leads as powered. Disconnect USB power to the USB-4431 and turn off any external sensor power before changing wiring.
2. With power removed, check the jack number, cable type, center contacts and connector fit. Seat the BNC and hand-tighten the sensor connector without twisting the cable. Do not use a damaged lead.
3. For a verified direct ICP connection, isolate one sensor in volts and confirm only its jack requests IEPE. If an open recurs, stop and isolate the suspect lead with a known-good replacement or test the disconnected cable. Do not bypass the fault or increase excitation.

Version 0.3.0 appended a shutdown warning to every powered acquisition error. From 0.3.1 the status reports the acquisition fault and shutdown separately. A 0 mA report requires a committed off configuration and matching driver readback for all requested channels. That readback cannot independently measure physical current.

### Continuous HDF5 format

`spectral-lab/continuous/1` stores a single Spectral Edge flight. Each enabled channel contains `data` in raw volts and `time` in seconds relative to the recording start. The source, device, requested and actual sample rates, approximate stream start UTC, first stream sample, channel profile, trigger and completion flag are file attributes. The impact table holds the file-relative trigger index and a possible-double flag. Recording mid-stream excludes events lacking a complete recorded pretrigger. A file remains incomplete until a clean close. The app rejects incomplete files during replay.

## 1 · Try the workbench now

From this folder, double-click **run.bat** or use `python -m spectral_lab`. The launcher uses the existing Python environment until a successful local setup. For a fresh computer use step 2 if packages are missing.

1. Choose **Impact demo** or launch `python -m spectral_lab --impact`. Start on **Accelerance / H1**. The virtual beam has three modes at 72, 288 and 648 Hz. Move the cursor over a peak to compare response magnitude, phase and coherence. Scroll to zoom, drag to pan and use **Reset view** to return.
2. Select hit **03** and open **Impact record**. Find the second contact about 11 ms after the first and the resulting dips in the force spectrum. That hit is preserved and excluded from the average.
3. Uncheck a clean hit. The H1 estimate updates. With just one included hit, the coherence plot stays empty because a single periodogram cannot demonstrate repeatability.
4. Save the run. Switch to **Soft** and add several hits. The force spectrum first falls below the demo threshold near 464 Hz. Compare the missing 648 Hz response with **Medium** or **Hard**. A tip change starts a separate run.
5. **Save run** writes every generated trace and review decision to HDF5. **Open run** replays this demo schema. **Export FRF** writes complex H1 and coherence for usable bins in both responses. Use Spectral Edge's time history or PSD tool to open the HDF5 file. Each impact appears as a separate flight, including rejected hits.

The virtual geometry and sensitivity-free simulator are independent of the hardware inventory. Changing a virtual tip only alters the modeled pulse. No material or calibration is inferred from a physical tip's color.

## 2 · Prepare Windows and Python

Use 64-bit Python 3.11. In PowerShell, `python --version` should report 3.11.x. A working Spectral Edge desktop installation may already supply all the demo dependencies. The launcher needs NumPy, h5py, PyQt6 and pyqtgraph.

1. For the full Python environment, double-click **setup.bat** with internet access. It creates `.venv` inside this folder, installs [requirements.txt](requirements.txt), checks imports and runs the inventory. It does not change Spectral Edge's environment or install a Windows driver.
2. If the inventory says the NI library cannot be loaded, continue to step 3. The Python `nidaqmx` package wraps the installed NI-DAQmx driver. The two installs serve different purposes.
3. **run.bat** uses the local environment after setup completes. To check it manually from this folder, run the commands below. No PowerShell activation or administrator shell is needed for the Python steps.

```powershell
.\.venv\Scripts\python.exe -m spectral_lab.bench
.\.venv\Scripts\python.exe -m unittest -v
```

## 3 · Commission the bare NI USB-4431

**For this first check, leave every BNC empty, including AO. Keep the amplifier disconnected.**

1. Run `winver`. Check the exact Windows edition and release against [NI's hardware and OS compatibility table](https://www.ni.com/en/support/documentation/compatibility/21/ni-hardware-and-operating-system-compatibility.html) for **USB-4431**. Use the [NI-DAQmx Windows download](https://www.ni.com/en/support/downloads/drivers/download.ni-daq-mx.html) supported by that combination. At review, NI listed 2026 Q4 for Windows 11. Verify the device entry and any build restrictions before installation.
2. With the USB unit unplugged, use NI's installer. Select the full driver with configuration support and NI Measurement & Automation Explorer (MAX). Accept the Windows administrator prompt if appropriate and restart if requested. No LabVIEW development installation is required for this Python workflow.
3. Plug the USB-4431 directly into the computer using a known data cable. Open **NI MAX → My System → Devices and Interfaces**. Select the physical USB-4431, note its device name, and run **Self-Test**. A simulated device or a stale listing does not count as a pass.
4. If Self-Test passes, open **Test Panels → Analog Input**, select a voltage input with excitation off and start briefly. Stop and close the panel so it releases the device. A floating input is only a communication check. It gives no useful noise floor, sensitivity or bias information.
5. Open **Hardware check** in Spectral Lab or launch **hardware.bat** directly. The initial scan only lists devices. If MAX and Spectral Lab report different results, use **Copy results** to retain the exact message.
6. Select the physical device. Confirm all BNC jacks are empty and the DAQ is idle. Choose **Run self-test**. The screen checks the product, hardware identity and four inputs. Changing the device or rescanning requires another self-test.
7. Leave **Wait 30 s for AC settling** checked and choose **Capture 2 seconds**. The driver commits and verifies the four AC inputs with excitation off, then the countdown runs on that same task. Check for 25,600 finite samples per channel at 12,800 samples/s on AI0–AI3. For a quick transfer check only, clear the wait checkbox before capture. Startup transients can dominate a quick record. [NI's USB-443x calibration procedure, page 5](https://docs-be.ni.com/bundle/373489a/raw/resource/enus/373489a.pdf#page=5) specifies a 30 s wait after a DC-to-AC change and explains why power-up matters.
8. **Save voltage record** writes the last successful capture to a new HDF5 file. Save before another capture or closing the screen. Open in Spectral Edge for review. Keep raw acquisitions outside source control.

### Review a voltage record

Use **Open voltage record** to inspect an earlier Spectral Lab USB-4431 check, including a v0.2.1 file. Replay works even if the scan fails. It clears the self-test confirmation and never starts a DAQ task. Select **Zoom to final 100 ms** to rescale each graph to that part of the raw trace. The voltage axes have independent scales.

**Check results** reports peak magnitude and RMS in volts over the entire record. The two right columns give the mean in mV and the RMS after mean removal in µV over just the last 100 ms. No fitting, filtering or sample deletion changes the saved voltages. A large initial signal can dominate the full RMS. Similar final fluctuations can coexist with different offsets. Open inputs do not establish noise floor, gain, timing alignment or calibration.

Desktop exports now record the requested wait in seconds as `post_commit_wait_s`. The UTC time comes from the host just before calling DAQmx Start Task. It is an approximate label. Use the DAQ sample clock for relative timing. Older records lack wait metadata and may include setup time in their timestamp.

### If the capture stops

Close any older Spectral Lab windows and relaunch **hardware.bat**. Check that the title says **v0.3.2**. With the BNCs empty and the NI MAX test panels closed, run the self-test and capture once. Capture runs in a separate process that verifies the same device identity, all four input settings and the sample clock before starting. If it stops, choose **Copy results** and keep the complete message, including the DAQmx function, any channel name and error code. A passing self-test alone does not establish that data transferred. After an error, any available **Last record** is from the previous successful capture.

### Alternative Python command

This optional command uses the Python `nidaqmx` package from **setup.bat**. Run only after the bare-device checks above. Use the exact NI MAX device name in place of `Dev1` and a fresh output filename. This command requests four simultaneous AC voltage inputs, ±10 V range, excitation off, and 25,600 samples per channel at 12,800 samples/s. It creates no output task.

```powershell
.\.venv\Scripts\python.exe -m spectral_lab.capture Dev1 "$env:TEMP\usb4431-check.h5"
```

The command rejects simulated devices, the wrong product, incomplete reads and invalid samples. The file stores the actual rate returned by DAQmx. Open it in Spectral Edge to inspect four voltage channels. The simulation replay dialog intentionally rejects this schema. If DAQmx rejects a channel property, record the exact error code and stop the check. Do not bypass the excitation setting.

| Symptom | Next check |
| --- | --- |
| MAX cannot find the unit | Check supported driver, direct USB port, cable and Windows Device Manager. Retest on another port. |
| MAX works, Python cannot import nidaqmx | Use hardware.bat for the native check. For the optional Python command run setup.bat. |
| DAQmx error −200090 | A driver component could not load in the calling process. Check MAX independently. If MAX passes, compare the Windows desktop launch with the failing environment before reinstalling anything. |
| Python imports but the DLL is missing | Check the NI-DAQmx system installation and restart Windows. |
| Device reserved or busy | Close MAX test panels and other programs holding DAQ tasks. |
| Only a simulated entry appears | Select the connected physical device in MAX and repeat Self-Test. |

## 4 · Prepare the sensors before applying excitation

| Input | Planned transducer | What to establish |
| --- | --- | --- |
| AI0 | PCB 086B02 impact hammer | Serial number, specific head, cap, tip and added mass. Record the matching calibration, units and force range. |
| AI1 | PCB 303A03 | A 10-32 Microdot cable plug mates to a [PCB 070A02](https://www.pcb.com/products?m=070a02) jack-to-BNC-plug adapter. Check polarity at the sensor, mounting, serial calibration and bandwidth. Archived nominal sensitivity is 10 mV/g. |
| AI2 | PCB 302A07 | Inspect the coax and verify the DAQ connector before use. The [PCB Series 300 catalog, p. 190 of the PDF](https://nehrpsearch.nist.gov/static/files/NSF/PB88107842.pdf#page=190) lists this ICP variant. Verify excitation for the installed sensor and lead. Keep readings in volts until its calibration is confirmed. |
| AI3 | Spare | Later use for another response, control accelerometer or measured interface force as the setup requires. |
| AO0 | Disconnected | Reserved for a future amplifier command after commissioning and protection tests. |

The [NI specification, pp. 1–6](https://docs-be.ni.com/bundle/usb-443x-seri/raw/resource/enus/372485e.pdf) gives four simultaneous 24-bit inputs at 1–102.4 kS/s per channel, software-selectable AC/DC coupling and 0 or 2.1 mA IEPE per input with 20 V minimum compliance. The AC response is down 3 dB at 0.8 Hz and 0.1 dB at 6 Hz. The [archived PCB 303A/303A03 sheet](https://www.tactileresearch.org/rcholewi/files/PCB_Accelerometer.pdf) specifies 2–20 mA and +18 to 24 V. That makes this a promising first sensor once its identity, condition and wiring are verified. Confirm the sensor's bias plus dynamic swing fits the available compliance, including cable effects.

For each transducer, record connector and polarity, excitation method, serial, calibration date, sensitivity with units, usable band, mount, axis and physical limits. Check the [PCB certificate finder](https://www.pcb.com/products/calibration-certificate-finder) or contact PCB about older hardware. The [historical PCB hammer calibration sheet, Appendix B, p. 57](https://pure.tue.nl/ws/files/4425107/640591.pdf) explains the cap and mass dependence. Its numbers belong to another unit. Never silently substitute its values or those of a modern 086C model.

Commission one verified sensor at a time. Connect with excitation off. Use a compatible ICP conditioner or the verified NI IEPE setting, never both on the same line. A charge-mode sensor needs an appropriate conditioner. Check bias using a suitable diagnostic or conditioner, then check the dynamic signal after settling. An AC waveform alone does not establish correct bias. See [PCB's ICP signal and bias explanation](https://www.pcb.com/industrial-sensors/accelerometers/precision-icp).

## 5 · Check the finite element interface

The example punch file contains just the three demo GRID positions in metres. It cannot be solved. With setup complete, the first command should print x = 0.23, 0.41 and 0.78. Use the second form with a matching BDF and real SOL 103 OP2. Substitute the actual subcase and GRID IDs.

```powershell
.\.venv\Scripts\python.exe -m spectral_lab.nastran examples\beam.pch 101+Z 102+Z 103+Z --punch
.\.venv\Scripts\python.exe -m spectral_lab.nastran model.bdf 101+Z 102-Z 103+Y --op2 modes.op2 --subcase 1
```

Positions are resolved through the BDF into basic coordinates in the model's own length units. The optional second table reports signed translational mode components in the requested channel order. Nonzero output frames, missing or duplicate target rows and complex modes are rejected. Confirm consistent units, geometry, boundary conditions and mode normalization separately. A sampled eigenvector is not an FRF.

## References for setup

- [NI USB-4431 product and documentation](https://www.ni.com/en/shop/hardware/sound-and-vibration/model-usb-4431)
- [NI MAX installation](https://knowledge.ni.com/KnowledgeArticleDetails?id=kA03q000000YGQwCAO) and [Windows Python setup](https://knowledge.ni.com/KnowledgeArticleDetails?id=kA00Z0000019Pf1SAE)
- [NI Python API](https://github.com/ni/nidaqmx-python), [device inventory](https://nidaqmx-python.readthedocs.io/en/stable/device.html) and [task timing and reads](https://nidaqmx-python.readthedocs.io/en/stable/task.html)
- [pyNastran GRID coordinates](https://pynastran-git.readthedocs.io/en/1.4/reference/bdf/cards/pyNastran.bdf.cards.nodes.html) and [OP2 eigenvectors](https://pynastran-git.readthedocs.io/en/1.4/quick_start/op2_demo.html)
