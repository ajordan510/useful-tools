"""Inspect translational test DOFs in a BDF and optional real SOL 103 OP2."""

import argparse
import csv
import re
import sys

import numpy as np


def parse_dof(text):
    match = re.fullmatch(r"([1-9][0-9]*)([+-])([XYZ])", text.upper())
    if not match:
        raise ValueError(f"Use a GRID and signed basic axis, e.g. 102+Z. Got {text!r}.")
    grid, sign, axis = match.groups()
    return int(grid), "XYZ".index(axis), 1 if sign == "+" else -1


def project(model, dofs, eigenvectors=None):
    """Return basic positions and mode columns in channel order.

    GRID output coordinates CD may differ from position coordinates CP.
    Fail closed for non-basic outputs until vector transforms are validated.
    """
    nodes = [parse_dof(dof) for dof in dofs]
    locations = []
    for grid, _, _ in nodes:
        if grid not in model.nodes:
            raise ValueError(f"GRID {grid} missing in BDF.")
        node = model.nodes[grid]
        if node.Cd() != 0:
            raise ValueError(f"GRID {grid} has CD={node.Cd()}. Transform output vectors first.")
        locations.append(node.get_position())
    if eigenvectors is None:
        return np.array(locations), None
    data = eigenvectors.data
    if np.iscomplexobj(data) or data.ndim != 3 or data.shape[2] < 3:
        raise ValueError("Expected real translational SOL 103 eigenvectors.")
    columns = []
    ids = np.asarray(eigenvectors.node_gridtype)
    for grid, axis, sign in nodes:
        rows = np.flatnonzero((ids[:, 0] == grid) & (ids[:, 1] == 1))
        if len(rows) != 1:
            raise ValueError(f"Expected exactly one OP2 GRID row for {grid}.")
        columns.append(sign * data[:, rows[0], axis])
    return np.array(locations), np.stack(columns, axis=1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bdf")
    parser.add_argument("dofs", nargs="+", help="e.g. 101+Z 102-Z 103+Y")
    parser.add_argument("--punch", action="store_true", help="Bulk data without case control")
    parser.add_argument("--op2")
    parser.add_argument("--subcase", type=int, default=1)
    args = parser.parse_args()
    try:
        from pyNastran.bdf.bdf import BDF
        model = BDF(debug=None)
        model.read_bdf(args.bdf, punch=args.punch, xref=True)
        eig = None
        if args.op2:
            from pyNastran.op2.op2 import OP2
            result = OP2(debug=None)
            result.read_op2(args.op2, combine=True, build_dataframe=False)
            eig = result.eigenvectors[args.subcase]
        xyz, modes = project(model, args.dofs, eig)
    except ImportError as exc:
        parser.error(f"Run setup.bat for pyNastran. {exc}")
    except (KeyError, ValueError, OSError) as exc:
        parser.error(f"Check model, subcase and GRID mapping. {exc}")

    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["dof", "basic_x", "basic_y", "basic_z"])
    for dof, position in zip(args.dofs, xyz):
        writer.writerow([dof, *position])
    if modes is not None:
        writer.writerow([])
        writer.writerow(["mode", *args.dofs])
        for mode, values in zip(eig.modes, modes, strict=True):
            writer.writerow([mode, *values])


if __name__ == "__main__":
    main()
