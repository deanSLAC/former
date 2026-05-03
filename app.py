#!/usr/bin/env python3
"""
SPEC Macro Generator for BL15-2 XAS Experiments
A simple web form to generate run macros like run1.mac
"""

from flask import Flask, render_template, request, jsonify
import os

app = Flask(__name__)

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/generate', methods=['POST'])
def generate():
    data = request.json

    # Validate required fields
    errors = []

    if not data.get('xas_macro'):
        errors.append('XAS macro file is required')

    samples = data.get('samples', [])
    if not samples:
        errors.append('At least one sample is required')

    for i, sample in enumerate(samples, 1):
        if not sample.get('name'):
            errors.append(f'Sample {i}: Name is required')
        if sample.get('sx') is None or sample.get('sx') == '':
            errors.append(f'Sample {i}: Sx position is required')
        if sample.get('sy') is None or sample.get('sy') == '':
            errors.append(f'Sample {i}: Sy position is required')
        if sample.get('sz') is None or sample.get('sz') == '':
            errors.append(f'Sample {i}: Sz position is required')
        if sample.get('cnt_sec') is None or sample.get('cnt_sec') == '':
            errors.append(f'Sample {i}: Count time is required')
        if sample.get('nbr_scan') is None or sample.get('nbr_scan') == '':
            errors.append(f'Sample {i}: Number of scans is required')
        if sample.get('emission') is None or sample.get('emission') == '':
            errors.append(f'Sample {i}: Emission energy is required')
        if sample.get('nbr_filter') is None or sample.get('nbr_filter') == '':
            errors.append(f'Sample {i}: Filter count is required')

    if errors:
        return jsonify({'success': False, 'errors': errors})

    # Generate the macro
    macro = generate_macro(data)
    return jsonify({'success': True, 'macro': macro})

def generate_macro(data):
    """Generate SPEC macro from form data"""
    lines = []

    # Header comment showing the scan function signature
    xas_func = data['xas_macro'].replace('.mac', '')
    lines.append(f"# {xas_func}  cntSec  nbrScan  emission  nbrFilter")
    lines.append("")

    # Load the XAS macro
    lines.append(f"qdo {data['xas_macro']}")
    lines.append("")

    # Open file logging
    lines.append("fsclose")
    lines.append("fson")
    lines.append("")

    # Generate sample sections
    for i, sample in enumerate(data['samples'], 1):
        lines.append(f"# PELLET {i}")
        lines.append(f"newfile {sample['name']}")
        lines.append(f"umv Sx {sample['sx']} Sy {sample['sy']} Sz {sample['sz']}")
        lines.append(f"{xas_func} {sample['cnt_sec']} {sample['nbr_scan']} {sample['emission']} {sample['nbr_filter']}")
        lines.append("")
        lines.append("")

    # Close file logging
    lines.append("fsclose")
    lines.append("")

    # Optional loop
    if data.get('loop_macro'):
        macro_name = data.get('macro_name', 'run1.mac')
        lines.append(f"qdo {macro_name}")

    return '\n'.join(lines)

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)
