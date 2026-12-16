%% Seawater wall-pressure PSD on a smooth flat plate
% Run this script in MATLAB R2016b or newer. No add-on toolboxes required.
% The structure wallPSD remains in the workspace. Edit the settings below.
% All spectra are one-sided in Pa^2/Hz. The two speeds are the local
% velocities at the boundary-layer edge, relative to the water.
% Assumes attached, fully turbulent flow with zero mean pressure gradient.
% These are model estimates at a point on a wall, with no transfer path.

%% Settings
reference_kt  = 3;      % Greater than 0, up to 5 kt
comparison_kt = 5;      % Can be smaller than or equal to the reference
temperature_C = 15;     % Integer from 5 through 25, ITTC standard seawater
station_m     = 2;      % Distance from the plate leading edge, in metres
probe_Hz      = 500;    % Any frequency from 10 through 10000 Hz
makePlots     = true;
csvFile       = '';     % Optional new file, e.g. 'wall_psd.csv'

%% Calculate, check and display the results
wallPSD = runModel(reference_kt, comparison_kt, temperature_C, station_m, probe_Hz);
printResults(wallPSD);
if makePlots
    plotSpectra(wallPSD);
end
if ~isempty(csvFile)
    writeSpectra(wallPSD, csvFile);
end

%% Model
function out = runModel(ref, cmp, temp, x, probe)
    validateattributes(ref,   {'double'}, {'scalar','real','finite','positive','<=',5});
    validateattributes(cmp,   {'double'}, {'scalar','real','finite','positive','<=',5});
    validateattributes(temp,  {'double'}, {'scalar','real','finite','integer','>=',5,'<=',25});
    validateattributes(x,     {'double'}, {'scalar','real','finite','positive'});
    validateattributes(probe, {'double'}, {'scalar','real','finite','>=',10,'<=',10000});
    [rho, nu] = seawater(temp);
    speeds = [1:5, ref, cmp];  % Columns 1-5 are fixed. Columns 6 and 7 are the pair.
    flow = plate(speeds, x, rho, nu);
    if any(flow.Re_x < 5e5)
        warning('wallPSD:Transition', ...
            'Re_x below 500,000 at one or more speeds. Check for transition before using these estimates.');
    end
    freq = (10:10000)';
    psd = goody(freq, flow);
    assert(all(isfinite(psd(:)) & psd(:)>0), 'Inputs exceed the numerical range of this model.');
    point = goody(probe, flow);          % Direct evaluation, including fractional Hz
    bands = integrateBands(flow);
    out.temperature_C = temp;
    out.station_m = x;
    out.rho_kg_m3 = rho;
    out.nu_m2_s = nu;
    out.speed_kt = speeds;
    out.flow = flow;
    out.frequency_Hz = freq;
    out.PSD_Pa2_per_Hz = psd;
    out.delta_Pa2_per_Hz = psd(:,7) - psd(:,6);
    out.ratio = psd(:,7) ./ psd(:,6);
    out.probe_Hz = probe;
    out.probePSD_Pa2_per_Hz = point;
    out.probeDelta_Pa2_per_Hz = point(7) - point(6);
    out.probeRatio = point(7) / point(6);
    out.band_Hz = [10 100; 100 1000; 1000 10000; 10 10000];
    out.variance_Pa2 = bands;
    out.rms_Pa = sqrt(bands);
    out.varianceShare = bands(1:3,:) ./ bands(4,:);
    out.rmsRatio = out.rms_Pa(:,7) ./ out.rms_Pa(:,6);
    % Regression checks use independent high-accuracy quadrature at the
    % default water condition, even when the displayed speeds have changed.
    if temp == 15 && x == 2
        p500 = goody(500, flow);
        assert(max(abs(p500([3 5]) ./ [0.0325995596606763 1.00287008415493] - 1)) < 1e-10, ...
               '500 Hz PSD regression check failed.');
        assert(max(abs(out.rms_Pa(4,[3 5]) ./ [13.5929340623443 37.2159644890033] - 1)) < 1e-6, ...
               'Integrated RMS regression check failed.');
    end
end

function flow = plate(kt, x, rho, nu)
    % Local turbulent flat-plate correlations, Cimbala, ME 320, Lesson 13D.
    U = kt .* (1852 / 3600);
    Re = U .* x ./ nu;
    delta = 0.38 .* x .* Re.^(-0.2);
    Cf = 0.059 .* Re.^(-0.2);
    tau = 0.5 .* rho .* U.^2 .* Cf;
    RT = delta .* tau ./ (rho .* nu .* U);
    flow.U_m_s = U;
    flow.Re_x = Re;
    flow.delta99_m = delta;
    flow.Cf_local = Cf;
    flow.tau_Pa = tau;
    flow.RT = RT;
    flow.time_s = delta ./ U;
end

function S = goody(f, flow)
    % Goody (2004), AIAA Journal 42, 1788-1794. doi:10.2514/1.9433
    % Column frequencies and row speeds give one column per speed.
    % Convert the per-rad/s spectrum to per-Hz with d(omega)/df = 2*pi.
    omegaStar = 2 .* pi .* f(:) .* flow.time_s;
    outer = (omegaStar.^0.75 + 0.5).^3.7;
    inner = (1.1 .* flow.RT.^(-0.57) .* omegaStar).^7;
    scale = 2 .* pi .* flow.tau_Pa.^2 .* flow.time_s;
    S = scale .* 3 .* omegaStar.^2 ./ (outer + inner);
end

function variance = integrateBands(flow)
    % Composite Simpson integration on z = ln(f), with df = f dz.
    % This is separate from the 1 Hz output grid to resolve the lower band.
    n = 100;                         % Even intervals per decade
    h = log(10) / n;
    weights = [1; repmat([4; 2], n/2-1, 1); 4; 1];
    variance = zeros(4, numel(flow.U_m_s));
    for d = 1:3
        f = 10.^(d + (0:n)' ./ n);
        variance(d,:) = (h/3) .* sum(weights .* f .* goody(f, flow), 1);
    end
    variance(4,:) = sum(variance(1:3,:), 1);
end

function [rho, nu] = seawater(t)
    % ITTC 7.5-02-01-03, rev. 03 (2024), Table 3.
    % https://ittc.info/media/11764/75-02-01-03.pdf#page=10
    % Absolute salinity 35.16504 g/kg, pressure 0.101325 MPa.
    % Columns are temperature (deg C), density (kg/m^3), viscosity (m^2/s).
    data = [
         5  1027.7225  1.57620e-6
         6  1027.6000  1.52880e-6
         7  1027.4662  1.48360e-6
         8  1027.3214  1.44060e-6
         9  1027.1659  1.39950e-6
        10  1027.0000  1.36040e-6
        11  1026.8238  1.32300e-6
        12  1026.6376  1.28730e-6
        13  1026.4416  1.25320e-6
        14  1026.2360  1.22050e-6
        15  1026.0210  1.18920e-6
        16  1025.7967  1.15920e-6
        17  1025.5633  1.13040e-6
        18  1025.3210  1.10280e-6
        19  1025.0700  1.07630e-6
        20  1024.8103  1.05080e-6
        21  1024.5421  1.02630e-6
        22  1024.2656  1.00270e-6
        23  1023.9808  9.80020e-7
        24  1023.6881  9.58180e-7
        25  1023.3873  9.37130e-7
    ];
    row = data(:,1) == t;
    rho = data(row,2);
    nu = data(row,3);
end

function printResults(w)
    fprintf('\nStandard seawater, %g deg C, x = %g m, rho = %.4f kg/m^3, nu = %.6g m^2/s\n', ...
        w.temperature_C, w.station_m, w.rho_kg_m3, w.nu_m2_s);
    fprintf('Probe = %g Hz. RMS covers 10 Hz to 10 kHz.\n', w.probe_Hz);
    fprintf('Case            kt         Re_x    delta (mm)    tau (Pa)    PSD (Pa^2/Hz)    RMS (Pa)\n');
    names = {'Sweep','Sweep','Sweep','Sweep','Sweep','Reference','Comparison'};
    for k = 1:7
        fprintf('%-11s %6.3g  %11.5g  %12.4f  %10.5g  %15.7g  %10.5g\n', ...
            names{k}, w.speed_kt(k), w.flow.Re_x(k), 1000*w.flow.delta99_m(k), ...
            w.flow.tau_Pa(k), w.probePSD_Pa2_per_Hz(k), w.rms_Pa(4,k));
    end
    fprintf('Probe change = %+.7g Pa^2/Hz, comparison / reference = %.7g\n', ...
        w.probeDelta_Pa2_per_Hz, w.probeRatio);
    fprintf('Band (Hz)      Reference (Pa RMS)   Comparison (Pa RMS)    RMS ratio\n');
    for d = 1:4
        fprintf('%4d-%-5d     %17.6g     %17.6g     %10.5g\n', ...
            w.band_Hz(d,1), w.band_Hz(d,2), w.rms_Pa(d,6), w.rms_Pa(d,7), w.rmsRatio(d));
    end
end

function plotSpectra(w)
    f = w.frequency_Hz;
    figure('Name','Seawater wall-pressure PSD','Color','w');
    subplot(2,1,1);
    loglog(f, w.PSD_Pa2_per_Hz(:,1:5), 'Color',[0.72 0.76 0.80], 'LineWidth',0.9);
    hold on
    ref = loglog(f,w.PSD_Pa2_per_Hz(:,6),'--','Color',[0.80 0.35 0.08],'LineWidth',1.8);
    cmp = loglog(f,w.PSD_Pa2_per_Hz(:,7),'-','Color',[0.00 0.38 0.47],'LineWidth',1.8);
    loglog([w.probe_Hz w.probe_Hz],w.probePSD_Pa2_per_Hz(6:7),'ko','MarkerSize',5);
    grid on
    xlim([10 10000]);
    ylabel('One-sided PSD (Pa^2/Hz)');
    title(sprintf('Seawater at %g ^{\\circ}C, x = %g m. Gray curves show 1 to 5 kt', ...
        w.temperature_C,w.station_m));
    legend([ref cmp],{sprintf('Reference %g kt',w.speed_kt(6)), ...
        sprintf('Comparison %g kt',w.speed_kt(7))},'Location','southwest');
    subplot(2,1,2);
    loglog(f,w.ratio,'Color',[0.08 0.23 0.40],'LineWidth',1.8);
    hold on
    loglog(w.probe_Hz,w.probeRatio,'ko','MarkerFaceColor','w');
    grid on
    xlim([10 10000]);
    xlabel('Frequency (Hz)');
    ylabel('PSD ratio');
    title(sprintf('Comparison / reference at %g Hz = %.5g',w.probe_Hz,w.probeRatio));
end

function writeSpectra(w, filename)
    % Use a fresh filename to avoid overwriting an earlier run.
    if exist(filename,'file')
        error('wallPSD:FileExists','Choose a new CSV filename. %s already exists.',filename);
    end
    fid = fopen(filename,'w');
    if fid < 0
        error('wallPSD:FileOpen','Cannot open %s for writing.',filename);
    end
    closeFile = onCleanup(@() fclose(fid)); %#ok<NASGU>
    fprintf(fid,'frequency_Hz');
    for k = 1:5
        fprintf(fid,',PSD_%dkt_Pa2_per_Hz',k);
    end
    fprintf(fid,',reference_%gkt_Pa2_per_Hz,comparison_%gkt_Pa2_per_Hz',w.speed_kt(6),w.speed_kt(7));
    fprintf(fid,',comparison_minus_reference_Pa2_per_Hz,comparison_over_reference\n');
    data = [w.frequency_Hz w.PSD_Pa2_per_Hz w.delta_Pa2_per_Hz w.ratio];
    fprintf(fid,['%d' repmat(',%.12g',1,9) '\n'],data.');
    fprintf('Wrote %s\n',filename);
end
