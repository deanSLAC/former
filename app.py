#!/usr/bin/env python3
"""
SPEC Macro Generator for BL15-2 XAS Experiments

Generates area-rastering run macros in two dialects:
  * Standard HERFD XAS   (run_template_move.mac style)
  * Advanced techniques  (run_template.mac style): per-sample element
    selection, xas_scan, RIXS emission sweeps and concentration scans.
"""

from flask import Flask, render_template, request, jsonify

app = Flask(__name__)

DEFAULT_ELEMENTS = ['As', 'Pb', 'W', 'Se', 'Zn', 'Hg']


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/generate', methods=['POST'])
def generate():
    data = request.json or {}

    errors = validate(data)
    if errors:
        return jsonify({'success': False, 'errors': errors})

    macro = generate_macro(data)
    return jsonify({'success': True, 'macro': macro})


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def _is_blank(v):
    return v is None or (isinstance(v, str) and v.strip() == '')


def _num(v):
    """Parse a form value as a float; returns None if not numeric."""
    if _is_blank(v):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _v(sample, key, fallback=''):
    """Pass a form value through verbatim (trimmed), with a fallback."""
    val = sample.get(key)
    if _is_blank(val):
        return fallback
    return str(val).strip()


def _elements(data):
    """Parse the comma/whitespace separated preload element list."""
    raw = _v(data, 'elements_preload')
    if not raw:
        return list(DEFAULT_ELEMENTS)
    parts = [p.strip() for chunk in raw.split(',') for p in chunk.split()]
    seen, out = set(), []
    for p in parts:
        if p and p not in seen:
            seen.add(p)
            out.append(p)
    return out or list(DEFAULT_ELEMENTS)


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------

def validate(data):
    errors = []
    advanced = bool(data.get('advanced'))

    if advanced:
        if _is_blank(data.get('elements_preload')):
            errors.append('Elements to preload is required in advanced mode')
    else:
        if _is_blank(data.get('xas_macro')):
            errors.append('XAS macro file is required')

    # Global beam / scan parameters
    for key, label in (
        ('h_fwhm', 'Horizontal FWHM'),
        ('v_fwhm', 'Vertical FWHM'),
        ('step_mult', 'Step multiplier'),
        ('scans_per_spot', 'Scans per spot'),
        ('fson_time', 'fson time'),
    ):
        val = _num(data.get(key))
        if val is None:
            errors.append(f'{label} is required and must be a number')
        elif val <= 0:
            errors.append(f'{label} must be greater than 0')

    samples = data.get('samples', [])
    if not samples:
        errors.append('At least one sample is required')

    if samples and not any(s.get('enabled') for s in samples):
        errors.append('At least one sample must be enabled (included in the run)')

    for i, sample in enumerate(samples, 1):
        if _is_blank(sample.get('name')):
            errors.append(f'Sample {i}: Name is required')

        # Bounding box (always emitted, so always required)
        box = {}
        for axis in ('sx', 'sy', 'sz'):
            for bound in ('lo', 'hi'):
                key = f'{axis}_{bound}'
                val = _num(sample.get(key))
                if val is None:
                    errors.append(f'Sample {i}: {axis.upper()} {bound.upper()} is required')
                box[key] = val

        # Dy_Dx divides by (SX_HI - SX_LO) -> must be non-zero
        if box.get('sx_lo') is not None and box.get('sx_hi') is not None:
            if box['sx_hi'] == box['sx_lo']:
                errors.append(f'Sample {i}: Sx HI must differ from Sx LO (the X range cannot be zero)')

        if advanced:
            _validate_advanced_sample(errors, i, sample)
        else:
            _validate_standard_sample(errors, i, sample)

    return errors


def _validate_standard_sample(errors, i, sample):
    if _num(sample.get('emission')) is None:
        errors.append(f'Sample {i}: Emission energy is required')
    time_sec = _num(sample.get('time_sec'))
    if time_sec is None or time_sec <= 0:
        errors.append(f'Sample {i}: Count time (sec) is required and must be greater than 0')
    if _num(sample.get('filters')) is None:
        errors.append(f'Sample {i}: Filter count is required')
    reps = _num(sample.get('repetitions'))
    if reps is None or reps < 1:
        errors.append(f'Sample {i}: Repetitions is required and must be at least 1')

    # Fixed-spot coordinates are only required when staying on one spot
    if not sample.get('change_spot'):
        for axis in ('sx_pos', 'sy_pos', 'sz_pos'):
            if _num(sample.get(axis)) is None:
                errors.append(
                    f'Sample {i}: {axis[:2].upper()} fixed-spot position is required '
                    f'when not moving across the sample')


def _validate_advanced_sample(errors, i, sample):
    if _is_blank(sample.get('element')):
        errors.append(f'Sample {i}: Element is required')

    xas_reps = _num(sample.get('xas_repetitions'))
    if xas_reps is None or xas_reps < 0:
        errors.append(f'Sample {i}: XAS repetitions is required (use 0 to skip XAS)')
    xas_on = xas_reps is not None and xas_reps > 0
    do_rixs = bool(sample.get('do_rixs'))

    if xas_on:
        xt = _num(sample.get('xas_time'))
        if xt is None or xt <= 0:
            errors.append(f'Sample {i}: XAS count time must be > 0 when XAS repetitions > 0')
        if _num(sample.get('xas_emiss_en')) is None:
            errors.append(f'Sample {i}: XAS emission energy is required when XAS repetitions > 0')
        if _num(sample.get('xas_filter')) is None:
            errors.append(f'Sample {i}: XAS filter is required when XAS repetitions > 0')

    if do_rixs:
        tr = _num(sample.get('time_rixs'))
        if tr is None or tr <= 0:
            errors.append(f'Sample {i}: RIXS count time must be > 0')
        for key, label in (
            ('emiss_en_start', 'RIXS emission start'),
            ('emiss_en_end', 'RIXS emission end'),
            ('emiss_en_step', 'RIXS emission step'),
            ('conc_energy', 'Concentration energy'),
            ('conc_emiss', 'Concentration emission'),
        ):
            if _num(sample.get(key)) is None:
                errors.append(f'Sample {i}: {label} is required for RIXS')
        if _num(sample.get('emiss_en_step')) == 0:
            errors.append(f'Sample {i}: RIXS emission step cannot be 0')

    if not xas_on and not do_rixs:
        errors.append(
            f'Sample {i}: enable XAS (repetitions > 0) and/or RIXS — '
            f'the sample currently does nothing')


# --------------------------------------------------------------------------
# Macro generation
# --------------------------------------------------------------------------

def generate_macro(data):
    advanced = bool(data.get('advanced'))
    samples = data['samples']
    n = len(samples)

    L = []
    _emit_header(L, data, advanced, n)
    _emit_beam_and_ranges(L, data, samples)
    _emit_includes(L, samples, data)
    for i, sample in enumerate(samples, 1):
        if advanced:
            _emit_advanced_sample(L, i, sample)
        else:
            _emit_standard_sample(L, i, sample, data)
    _emit_footer(L, n, data.get('auto_requeue', True))

    return '\n'.join(L)


def _emit_header(L, data, advanced, n):
    fson_time = _v(data, 'fson_time', '0.05')

    if advanced:
        for el in _elements(data):
            L.append(f"qdo {el}_XAS.mac")
        L.append("")
        L.append("qdo run_scans.mac")
        L.append("qdo select_element.mac")
        L.append("")
        L.append("#########################################")
        L.append("#########################################")
        L.append("#########################################")
        for i in range(1, n + 1):
            L.append(f"global SX_POS{i}, SY_POS{i}, SZ_POS{i}")
        L.append("global " + ", ".join(f"doit{i}" for i in range(1, n + 1)))
        for i in range(1, n + 1):
            L.append(f"doit{i}=0")
        L.append("")
        L.append("global ELEMENT_LINE")
        L.append("global ELEMENT")
        L.append("")
        L.append("global doit")
        L.append("")
        L.append(f"fson {fson_time}")
        L.append("fsclose")
        L.append("")
        L.append("")
    else:
        xas_file = str(data['xas_macro']).strip()
        L.append(f"qdo {xas_file}")
        L.append("")
        for i in range(1, n + 1):
            L.append(f"global SX_POS{i}, SY_POS{i}, SZ_POS{i}")
        L.append("global " + ", ".join(f"doit{i}" for i in range(1, n + 1)))
        for i in range(1, n + 1):
            L.append(f"doit{i}=0")
        L.append("")
        L.append("global doit")
        L.append("")
        L.append(f"fson {fson_time}")
        L.append("fsclose")
        L.append("")
        L.append("")


def _emit_beam_and_ranges(L, data, samples):
    h_fwhm = _v(data, 'h_fwhm', '0.710')
    v_fwhm = _v(data, 'v_fwhm', '0.160')
    mult = _v(data, 'step_mult', '2')

    L.append("# beam size:")
    L.append(f"horizontal_FWHM = {h_fwhm}")
    L.append(f"vertical_FWHM   = {v_fwhm}")
    L.append("")

    for i, sample in enumerate(samples, 1):
        sx_lo, sx_hi = _v(sample, 'sx_lo'), _v(sample, 'sx_hi')
        sy_lo, sy_hi = _v(sample, 'sy_lo'), _v(sample, 'sy_hi')
        sz_lo, sz_hi = _v(sample, 'sz_lo'), _v(sample, 'sz_hi')

        L.append("######################################################")
        L.append(f"## sample {i}: coordinates and ranges  #################")
        L.append("######################################################")
        L.append("")
        L.append(f"SZ_LO{i} = {sz_lo}")
        L.append(f"SZ_HI{i} = {sz_hi}")
        L.append("")
        L.append(f"SX_LO{i} = {sx_lo}")
        L.append(f"SX_HI{i} = {sx_hi}")
        L.append("")
        L.append(f"SY_LO{i} = {sy_lo}")
        L.append(f"SY_HI{i} = {sy_hi}")
        L.append("")
        L.append(f"SX_DEL{i} = horizontal_FWHM * {mult}")
        L.append(f"SZ_DEL{i} = vertical_FWHM * {mult}")
        L.append(f"Dy_Dx{i} = (SY_HI{i} - SY_LO{i}) / (SX_HI{i} - SX_LO{i})")
        L.append(f"SY_DEL{i} = SX_DEL{i}*Dy_Dx{i}")
        L.append("")
        L.append(
            f"sample_{i} = [SX_LO{i}, SX_HI{i}, SY_LO{i}, SY_HI{i}, "
            f"SZ_LO{i}, SZ_HI{i}, SX_DEL{i}, SY_DEL{i}, SZ_DEL{i}, {i}]")
        L.append("")
        L.append(
            f"totNpts  = (int((SX_HI{i} - SX_LO{i})/SX_DEL{i}) + 1)*"
            f"((int((SZ_HI{i} - SZ_LO{i})/SZ_DEL{i}) +1))")
        L.append(f'p "number of points on sample {i}: ", totNpts')
        L.append("")
        L.append("")


def _emit_includes(L, samples, data):
    scans_per_spot = _v(data, 'scans_per_spot', '1')

    L.append("#########################################")
    L.append("#########################################")
    L.append("#########################################")
    L.append("")
    L.append("")
    L.append("# samples to include:")
    for i, sample in enumerate(samples, 1):
        L.append(f"do_sample_{i} = {1 if sample.get('enabled') else 0}")
    L.append("")
    L.append("")
    L.append("##########################################")
    L.append("")
    L.append("# scans per spot if changing spots:")
    L.append(f"SCANS_PER_SPOT = {scans_per_spot}")
    L.append("")


def _emit_standard_sample(L, i, sample, data):
    xas_file = str(data['xas_macro']).strip()
    xas_func = xas_file[:-4] if xas_file.endswith('.mac') else xas_file
    change_spot = 1 if sample.get('change_spot') else 0
    # Fixed-spot coords: default to the box low corner if not provided
    sx_pos = _v(sample, 'sx_pos', _v(sample, 'sx_lo'))
    sy_pos = _v(sample, 'sy_pos', _v(sample, 'sy_lo'))
    sz_pos = _v(sample, 'sz_pos', _v(sample, 'sz_lo'))

    L.append("######################################################")
    L.append(f"## sample {i}:  ########################################")
    L.append("######################################################")
    L.append("")
    L.append(f"if (do_sample_{i} == 1) {{")
    L.append(
        f'p "\\n Starting sample {i} \\n"; '
        f'eval(sprintf("umv Sx %f Sy %f Sz %f", SX_POS{i}, SY_POS{i}, SZ_POS{i})); '
        f"MYSAMPLE = sample_{i}")
    L.append("")
    L.append("")
    L.append("#####################################################################################################")
    L.append(f"# begin of what you like for sample {i}")
    L.append(f"newfile {_v(sample, 'name')}")
    L.append("")
    L.append(f"FILTERS = {_v(sample, 'filters', '0')}")
    L.append(f"EMISS_ENERGY = {_v(sample, 'emission')}")
    L.append(f"TIME_SEC = {_v(sample, 'time_sec')}")
    L.append(f"REPETITIONS = {_v(sample, 'repetitions')}")
    L.append("")
    L.append("# change_spot = 1 --> move on the sample")
    L.append("# change_spot = 0 --> stay on the same spot")
    L.append(f"change_spot = {change_spot}")
    L.append("")
    L.append("# only relevant if you stay at the very same spot:")
    L.append("if (change_spot == 0){")
    L.append(f"  SX_POS{i} = {sx_pos}")
    L.append(f"  SY_POS{i} = {sy_pos}")
    L.append(f"  SZ_POS{i} = {sz_pos}")
    L.append(f'  eval(sprintf("umv Sx %f Sy %f Sz %f", SX_POS{i}, SY_POS{i}, SZ_POS{i}))')
    L.append("}")
    L.append("")
    L.append("# XAS scans either on the same spot, or on changing spots:")
    L.append("for (iii = 0; iii < REPETITIONS; iii += 1) {")
    L.append("    if (change_spot == 1) {doit = nextSpot_MS(MYSAMPLE)}")
    L.append("    else {doit = 1}")
    L.append(
        f'    if (doit==1) {{eval(sprintf("{xas_func} %f %d %f %d", '
        f"TIME_SEC, SCANS_PER_SPOT, EMISS_ENERGY, FILTERS))}}")
    L.append("}")
    L.append("")
    L.append("")
    L.append(f"# end of what you like for sample {i}")
    L.append("#####################################################################################################")
    L.append("")
    L.append("")
    L.append(f"doit{i} = doit")
    L.append("}")
    L.append("")
    L.append("")


def _emit_advanced_sample(L, i, sample):
    change_spot = 1 if sample.get('change_spot') else 0
    element = _v(sample, 'element', 'Se')
    do_rixs = 1 if sample.get('do_rixs') else 0

    L.append("########################################################################")
    L.append(f"## sample {i}:  ##########################################################")
    L.append("########################################################################")
    L.append("")
    L.append(f"if (do_sample_{i} == 1) {{")
    L.append(
        f'p "\\n Starting sample {i} \\n"; '
        f'eval(sprintf("umv Sx %f Sy %f Sz %f", SX_POS{i}, SY_POS{i}, SZ_POS{i})); '
        f"MYSAMPLE = sample_{i}; doit=0")
    L.append("")
    L.append("######################################################")
    L.append(f"# begin of what you like for sample {i}")
    L.append("")
    L.append("# change_spot = 1 --> move on the sample")
    L.append("# change_spot = 0 --> stay on the same spot")
    L.append(f"change_spot = {change_spot}")
    L.append("")
    L.append(f'ELEMENT = "{element}"')
    L.append("")
    L.append(f"newfile {_v(sample, 'name')}")
    L.append("")
    L.append("# XAS:")
    L.append(f"XAS_FILTER = {_v(sample, 'xas_filter', '2')}")
    L.append(f"XAS_EMISS_EN = {_v(sample, 'xas_emiss_en', '0')}")
    L.append(f"XAS_REPETITIONS = {_v(sample, 'xas_repetitions', '0')}")
    L.append(f"XAS_TIME = {_v(sample, 'xas_time', '0.5')}")
    L.append("")
    L.append("")
    L.append("# RIXS:")
    L.append(f"do_RIXS = {do_rixs}")
    L.append(f"TIME_rixs = {_v(sample, 'time_rixs', '0.5')}")
    L.append(f"EMISS_EN_START = {_v(sample, 'emiss_en_start', '0')}")
    L.append(f"EMISS_EN_END   = {_v(sample, 'emiss_en_end', '0')}")
    L.append(f"EMISS_EN_STEP  = {_v(sample, 'emiss_en_step', '0')}")
    L.append("")
    L.append("# concentration scan:")
    L.append(f"CONC_ENERGY = {_v(sample, 'conc_energy', '0')}")
    L.append(f"CONC_EMISS  = {_v(sample, 'conc_emiss', '0')}")
    L.append("")
    L.append("")
    L.append("# do some xas scans")
    L.append("if ( XAS_REPETITIONS > 0 ) {")
    L.append("   select_element(ELEMENT)")
    L.append("   xas_scan([XAS_FILTER,XAS_EMISS_EN,XAS_REPETITIONS,XAS_TIME,ELEMENT,SCANS_PER_SPOT]) ")
    L.append("   #xas_scan_LO([XAS_FILTER,XAS_EMISS_EN,XAS_REPETITIONS,XAS_TIME,ELEMENT,SCANS_PER_SPOT])")
    L.append("}")
    L.append("")
    L.append("# RIXS:")
    L.append("if (do_RIXS>0) {")
    L.append("  for (EMISS_EN = EMISS_EN_START; EMISS_EN >= EMISS_EN_END; EMISS_EN += EMISS_EN_STEP) {")
    L.append("      doit = nextSpot_LO(MYSAMPLE)")
    L.append('      if (doit==1) {eval(sprintf("%s_cee %f %d %f %d", ELEMENT, TIME_rixs, SCANS_PER_SPOT, EMISS_EN, FILTER))}')
    L.append("  }")
    L.append("  # do concentration scan")
    L.append('  eval(sprintf("do_concentration(MYSAMPLE, CONC_ENERGY, CONC_EMISS)"))')
    L.append("}")
    L.append("")
    L.append("")
    L.append(f"# end of what you like for sample {i}")
    L.append("######################################################")
    L.append("")
    L.append(f"doit{i} = doit")
    L.append("}")
    L.append("")
    L.append("")


def _emit_footer(L, n, auto_requeue):
    L.append("# -----------------------------------------------------")
    L.append("# -----------------------------------------------------")
    L.append("# -----------------------------------------------------")
    L.append("# -----------------------------------------------------")
    L.append("")
    if auto_requeue:
        doit_sum = "+".join(f"doit{i}" for i in range(1, n + 1))
        L.append(f"if (({doit_sum})>0.5) {{")
        L.append('   eval(sprintf("qdo \\"%s\\"", GLOBAL_RUN_MACRO_FILENAME))')
        L.append("}")
        L.append("else { ")
        L.append("   fsclose")
        L.append('   p " "')
        L.append('   p " All samples have been used. The script ends. "')
        L.append('   p " "')
        L.append("}")
    else:
        L.append("fsclose")
        L.append('p " "')
        L.append('p " Run complete. "')
        L.append('p " "')


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=8000, debug=True)
