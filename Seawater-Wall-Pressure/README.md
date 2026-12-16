# Seawater wall-pressure PSD

Estimate the one-sided pressure spectrum at a point on a smooth, flat surface in seawater. Compare any two positive speeds through 5 knots over 10 Hz to 10 kHz. The tools report PSD and its signed change in Pa²/Hz, pressure variance in Pa², RMS pressure in Pa, and dimensionless ratios.

- [Seawater-Wall-PSD.xlsx](Seawater-Wall-PSD.xlsx) contains the editable calculator and two live charts. No macros or external data connections are required.
- [seawater_wall_psd.m](seawater_wall_psd.m) calculates and plots the spectra in MATLAB. It can also export a CSV at 1 Hz spacing.
- [Seawater-Wall-PSD.pdf](Seawater-Wall-PSD.pdf) explains the equations, frequency dependence, temperature sensitivity, assumptions and numerical checks.

## Try the example

Use 3 kt for the reference speed and 5 kt for the comparison, with 15 °C water, a station 2 m downstream of the leading edge, and a 500 Hz probe. These are modeled values.

| Quantity | Reference | Comparison | Comparison / reference |
| --- | ---: | ---: | ---: |
| PSD at 500 Hz (Pa²/Hz) | 0.0325996 | 1.002870 | 30.7633 |
| RMS over 10 Hz to 10 kHz (Pa) | 13.59293 | 37.21596 | 2.73789 |

The signed PSD change is +0.970271 Pa²/Hz at 500 Hz. At 4 kHz the ratio is about 248, yet the absolute change there is only 0.000290 Pa²/Hz. Compare both quantities when deciding which frequency band contributes the most variance.

## Excel

Open **Compare** and edit the five input cells. Use the local velocity at the edge of the boundary layer.

| Cell | MATLAB setting | Meaning |
| --- | --- | --- |
| B8 | `reference_kt` | Reference speed, greater than 0 through 5 kt |
| C8 | `comparison_kt` | Second speed, greater than 0 through 5 kt |
| D8 | `temperature_C` | Integer temperature, 5 through 25 °C |
| E8 | `station_m` | Positive distance from the leading edge in m |
| F8 | `probe_Hz` | Frequency from 10 to 10,000 Hz, including fractional values |

Row 14 reports the probe results and the full-band RMS. Rows 20–23 show band RMS, variance and each band's share of the total. **Flow** contains intermediate quantities, five fixed speeds and selected frequencies. **Spectra** contains the 301-point logarithmic grid, with the reference in column H and the comparison in I. **Water** contains the ITTC data and sources.

## MATLAB

Open the script, adjust the settings at the top and run the entire file. It uses local functions and implicit expansion, so use MATLAB R2016b or newer. Set `makePlots = false` to run without figures. Set `csvFile` to a new filename to export the spectra, difference and ratio.

The result is stored in `wallPSD`. For example, with the default settings, these commands display the PSD at 500 Hz and the last row of the band RMS array.

```matlab
seawater_wall_psd
wallPSD.probePSD_Pa2_per_Hz(6:7)
wallPSD.rms_Pa(end,6:7)
wallPSD.probeRatio
```

Columns 1–5 are the fixed 1–5 kt sweep. Columns 6 and 7 are the selected pair, even when the two speeds coincide. The default water temperature and station activate numerical assertions on the fixed 3 and 5 kt results. Setting both speeds equal should give zero change and a ratio of one at every frequency.

## Method and limits

The calculation uses [Goody's wall-pressure spectrum](https://doi.org/10.2514/1.9433) and [local flat-plate correlations](https://www.me.psu.edu/cimbala/me320/Lesson_Notes/Fluid_Mechanics_Lesson_13D.pdf#page=3). [ITTC Table 3](https://ittc.info/media/11764/75-02-01-03.pdf#page=10) supplies density and kinematic viscosity for standard seawater at 35.16504 g/kg absolute salinity and 1 atm. Temperature selects a table row. Pressure and salinity are fixed.

Both tools evaluate the selected frequency directly and integrate the PSD over each decade using Simpson's rule with 100 intervals in log frequency. The change of variable includes the frequency factor in df = f d(ln f). Add the band variances before taking the square root. The separate 1 Hz MATLAB grid is for plotting and export.

The model assumes fully turbulent, attached flow and zero mean pressure gradient. The low Reynolds number warning is a prompt to check transition. Surface roughness, curvature, separation and pressure gradients can change the spectrum. [Water-tunnel tests by Zhao et al.](https://doi.org/10.1016/j.oceaneng.2026.126710) found limitations in Goody's predictions for their plate. Use measured wall pressure to check absolute levels. An interior sensor response requires a separate transmission model.

