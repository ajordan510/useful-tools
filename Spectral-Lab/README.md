# Spectral Lab

**v0.2.1 · Windows desktop preview · 23 December 2026**

**Already installed NI-DAQmx?** Close the NI MAX test panels, leave only USB connected and double-click **hardware.bat**. Select the USB-4431, confirm the empty jacks, run **Self-Test**, then choose **Capture 2 seconds**. The hardware screen uses the Windows driver directly. It needs the same desktop Python packages as the simulator and no extra Python driver package.

Start with an impact test. The first engineering goal is to reproduce a beam's modes with a hammer, compare them with SOL 103, and reopen every impact in [Spectral Edge](https://github.com/ajordan510/spectral-edge). Shaker monitoring and control come later. See the [development and verification plan](PLAN.md).

| Available now | Status |
| --- | --- |
| Native PyQt6 workbench | Offline beam simulation. No driver or sign-in needed. |
| Impact review | Inspect force, response and relative force spectrum. Exclude hits, review double contacts and change tips between runs. |
| Frequency response | Complex H1 accelerance, wrapped phase, coherence, linked cursor and CSV export. |
| HDF5 | Save and replay simulated runs. Read individual impacts with Spectral Edge. |
| Hardware check | Read-only inventory on opening. Explicit NI Self-Test and input acquisition on a physical USB-4431. |
| Voltage record | Four simultaneous AC voltage inputs, excitation off, two-second preview and Spectral Edge HDF5 export. |
| pyNastran | Experimental command to map GRID locations and project real SOL 103 modes. Array mapping tested. Real file checks pending. |

**The impact workbench is simulated.** Only the separate hardware check and voltage command read physical inputs. This release has no live hammer trigger, IEPE enable command, curve fitter, analog output or shaker controller. Leave AO disconnected.

## 1 · Try the workbench now

From this folder, double-click **run.bat** or use `python -m spectral_lab`. The launcher uses the existing Python environment until a successful local setup. For a fresh computer use step 2 if packages are missing.

1. Start on **Accelerance / H1**. The virtual beam has three modes at 72, 288 and 648 Hz. Move the cursor over a peak to compare response magnitude, phase and coherence. Scroll to zoom, drag to pan and use **Reset view** to return.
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
7. Choose **Capture 2 seconds**. Check for 25,600 finite samples on each of AI0–AI3 at 12,800 samples/s. The screen checks the actual rate, AC coupling and disabled excitation. The graphs show raw volts. The peak and RMS include startup settling. These open-input values are unsuitable for calibration or input noise estimates.
8. **Save voltage record** writes the last successful capture to a new HDF5 file. Save before another capture or closing the screen. Open in Spectral Edge for review. Keep raw acquisitions outside source control.

### If the capture stops

Close any older Spectral Lab windows and relaunch **hardware.bat**. Check that the title says **v0.2.1**. With the BNCs empty and the NI MAX test panels closed, run the self-test and capture once. Capture runs in a separate process that verifies the same device identity, all four input settings and the sample clock before starting. If it stops, choose **Copy results** and keep the complete message, including the DAQmx function, any channel name and error code. A passing self-test alone does not establish that data transferred. After an error, any available **Last record** is from the previous successful capture.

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
| AI1 | PCB 303A03 | Check leads, polarity, mounting, serial calibration and bandwidth. Archived nominal sensitivity is 10 mV/g. |
| AI2 | Reported PCB 301A07 | Verify the engraving and electrical requirements. A historical hammer sheet also mentions 302A07. Treat these as distinct until confirmed. |
| AI3 | Spare | Later use for another response, control accelerometer or measured interface force as the setup requires. |
| AO0 | Disconnected | Reserved for a future amplifier command after commissioning and protection tests. |

The [NI specification, pp. 1–6](https://docs-be.ni.com/bundle/usb-443x-seri/raw/resource/enus/372485e.pdf) gives four simultaneous 24-bit inputs at 1–102.4 kS/s per channel, software-selectable AC/DC coupling and 0 or 2.1 mA IEPE per input with 20 V minimum compliance. The AC response is down 3 dB at 0.8 Hz and 0.1 dB at 6 Hz. The [archived PCB 303A/303A03 sheet](https://www.tactileresearch.org/rcholewi/files/PCB_Accelerometer.pdf) specifies 2–20 mA and +18 to 24 V. That makes this a promising first sensor once its identity, condition and wiring are verified. Confirm the sensor's bias plus dynamic swing fits the available compliance, including cable effects.

For each transducer, record connector and polarity, excitation method, serial, calibration date, sensitivity with units, usable band, mount, axis and physical limits. Check the [PCB certificate finder](https://www.pcb.com/products/calibration-certificate-finder) or contact PCB about older hardware. The [historical PCB hammer calibration sheet, Appendix B, p. 57](https://pure.tue.nl/ws/files/4425107/640591.pdf) explains the cap and mass dependence. Its numbers belong to another unit. Never silently substitute its values or those of a modern 086C model.

Use one verified sensor at a time in a future input-only setup. Connect with excitation off. Use a compatible ICP conditioner or the verified NI IEPE setting, never both on the same line. A charge-mode sensor needs an appropriate conditioner. Check bias using a suitable diagnostic or conditioner, then check the dynamic signal after settling. An AC waveform alone does not establish correct bias. See [PCB's ICP signal and bias explanation](https://www.pcb.com/industrial-sensors/accelerometers/precision-icp).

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
