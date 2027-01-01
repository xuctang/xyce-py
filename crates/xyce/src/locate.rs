use std::{
    fs, io,
    path::{Path, PathBuf},
};

/// Find Xyce on `PATH`, then the newest of Sandia's installations.
pub fn find_xyce() -> io::Result<PathBuf> {
    find_program("Xyce").or_else(|_| {
        installed_xyce().ok_or_else(|| {
            io::Error::new(
                io::ErrorKind::NotFound,
                "Xyce executable was not found on PATH or in known installations",
            )
        })
    })
}

/// Find a program by its name on `PATH`, never in the working directory.
pub fn find_program(name: &str) -> io::Result<PathBuf> {
    let path = std::env::var_os("PATH").unwrap_or_default();
    // An empty entry would mean the working directory.
    let folders = std::env::split_paths(&path).filter(|folder| !folder.as_os_str().is_empty());
    let folders = std::env::join_paths(folders).map_err(io::Error::other)?;
    let found = (!folders.is_empty())
        .then(|| which::which_in_global(name, Some(folders)).ok()?.next())
        .flatten()
        .ok_or_else(|| {
            io::Error::new(
                io::ErrorKind::NotFound,
                format!("{name} was not found on PATH"),
            )
        })?;
    std::path::absolute(found)
}

/// Anchor a path to an executable file, without following launcher links.
pub(crate) fn executable(path: &Path) -> io::Result<PathBuf> {
    let file = fs::metadata(path)?;
    let path = std::path::absolute(path)?;
    if !file.is_file() || which::which_global(&path).is_err() {
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            "not an executable file",
        ));
    }
    Ok(path)
}

/// Where Sandia's installers put Xyce.
#[cfg(windows)]
fn installed_xyce() -> Option<PathBuf> {
    let programs = std::env::var_os("ProgramFiles").unwrap_or_else(|| "C:/Program Files".into());
    newest(Path::new(&programs), &["Xyce"], "bin/Xyce.exe")
}

/// Where Sandia's installers put Xyce.
#[cfg(not(windows))]
fn installed_xyce() -> Option<PathBuf> {
    newest(
        Path::new("/usr/local"),
        &["Xyce-Release-", "XyceNF_"],
        "bin/Xyce",
    )
}

fn newest(root: &Path, prefixes: &[&str], program: &str) -> Option<PathBuf> {
    fs::read_dir(root)
        .ok()?
        .flatten()
        .filter_map(|entry| {
            let name = entry.file_name().into_string().ok()?;
            prefixes
                .iter()
                .any(|prefix| name.starts_with(prefix))
                .then_some(())?;
            let path = executable(&entry.path().join(program)).ok()?;
            Some((version(&name), path))
        })
        .max()
        .map(|(_, path)| path)
}

fn version(name: &str) -> Vec<u64> {
    name.split(|c: char| !c.is_ascii_digit())
        .filter_map(|number| number.parse().ok())
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn install(root: &Path, name: &str) -> PathBuf {
        let program = root.join(name).join("Xyce");
        fs::create_dir_all(root.join(name)).unwrap();
        // A copy of a real program is executable on every platform.
        fs::copy(std::env::current_exe().unwrap(), &program).unwrap();
        program
    }

    #[test]
    fn the_newest_version_wins_numerically() {
        let root = tempfile::tempdir().unwrap();
        install(root.path(), "XyceNF_7.9");
        let newest_program = install(root.path(), "XyceNF_7.10");
        install(root.path(), "Other_9.0");
        fs::create_dir(root.path().join("XyceNF_8.0")).unwrap();
        assert_eq!(
            newest(root.path(), &["XyceNF_"], "Xyce"),
            Some(newest_program)
        );
    }

    #[test]
    fn launch_paths_keep_the_kind_of_their_error() {
        let root = tempfile::tempdir().unwrap();
        let missing = executable(&root.path().join("missing")).unwrap_err();
        assert_eq!(missing.kind(), io::ErrorKind::NotFound);
        let directory = executable(root.path()).unwrap_err();
        assert_eq!(directory.kind(), io::ErrorKind::PermissionDenied);
    }

    #[cfg(unix)]
    #[test]
    fn a_file_without_execute_permission_is_refused() {
        let root = tempfile::tempdir().unwrap();
        let plain = root.path().join("Xyce");
        fs::write(&plain, "text").unwrap();
        assert_eq!(
            executable(&plain).unwrap_err().kind(),
            io::ErrorKind::PermissionDenied
        );
    }

    #[cfg(unix)]
    #[test]
    fn a_launcher_link_keeps_its_own_name() {
        let root = tempfile::tempdir().unwrap();
        let link = root.path().join("Xyce");
        std::os::unix::fs::symlink(std::env::current_exe().unwrap(), &link).unwrap();
        assert_eq!(executable(&link).unwrap(), link);
    }
}
