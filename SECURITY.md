# Security Policy

## Supported Versions

`xyce-py` provides security fixes for the latest public release line.

## Reporting a Vulnerability

Report suspected vulnerabilities through [GitHub private vulnerability reporting](https://github.com/xuctang/xyce-py/security/advisories/new).
Do not disclose vulnerabilities, exploit details, or sensitive reproduction data
in public issues, pull requests, or discussions.

Please include:

- affected `xyce-py` version;
- Python version and operating system;
- whether the issue involves raw netlists, generated netlists, output parsing,
  subprocess execution, or packaging;
- a minimal reproduction when safe to share.

## Scope

This policy covers vulnerabilities in the `xyce-py` wrapper, including Python
input validation, file handling, subprocess invocation, output collection,
packaging, and release automation.

Vulnerabilities in the Sandia Xyce simulator, XDM, ADMS, model code, or external
netlist content should be reported to the responsible upstream project. When an
upstream simulator issue affects `xyce-py` users, this project may document the
impact or add wrapper-side mitigations, but it does not own the simulator fix.
