# Release runbook

1. Check the package version, citation metadata, changelog, migration examples and generated reference. Set the changelog date when the release date is known. Check that versioned README links use the intended tag and point to tracked files. Review the supported Python versions against actual CI results.
2. Run CI on the release commit. Verify that the wheel executed the real Xyce tests and notebooks, that the source distribution installed independently, and that the installed package came from the artifact. Confirm the Xyce version in the job log. Hosted Linux installs the [nixpkgs Xyce package](https://github.com/NixOS/nixpkgs/blob/nixos-unstable/pkgs/by-name/xy/xyce/package.nix).
3. Check that the trusted publisher still points to `publish.yml` and environment `pypi`. A push of a matching `v<version>` tag starts publication. Create and push it only when authorized to publish.
4. The tag run calls CI and audits dependencies before uploading its tested wheel and source archive. Review the exact-version installation check. If publication succeeded but the check failed, diagnose the installation separately before taking any further release action.
