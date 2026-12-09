// Where the shell finds things: the pieces' data folder, the Python engine and its caches.
//
// Each value comes from, in this order: an environment variable (one launch), the settings file
// (<app config>/settings.json, the installed app's own choice), the checkout this binary was built from (a
// developer's default), the app-data folder (an installed app's default).
//
//   {
//     "dataDir": "D:/Orchestra/pieces",
//     "engine": { "python": "C:/.../python.exe", "root": "C:/.../virtual_orchestra",
//                 "musicCacheDir": "...", "numbaCacheDir": "..." }
//   }
//
//   VO_DATA_DIR, VO_ENGINE_ROOT, VO_PYTHON, MUSIC_CACHE_DIR, NUMBA_CACHE_DIR
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

#[derive(Debug, Default, Deserialize)]
#[serde(default, rename_all = "camelCase")]
pub struct SettingsFile {
    pub data_dir: Option<PathBuf>,
    pub engine: EngineFile,
}

#[derive(Debug, Default, Deserialize)]
#[serde(default, rename_all = "camelCase")]
pub struct EngineFile {
    pub python: Option<String>,
    pub root: Option<PathBuf>,
    pub music_cache_dir: Option<PathBuf>,
    pub numba_cache_dir: Option<PathBuf>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Settings {
    /// The settings file that was looked for (it need not exist).
    pub file: PathBuf,
    /// A problem with the settings file, if it exists and could not be read.
    pub file_error: Option<String>,
    pub data_dir: PathBuf,
    pub engine: EngineSettings,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct EngineSettings {
    pub python: String,
    /// The folder that holds music/vo.py; None when there is no engine to run.
    pub root: Option<PathBuf>,
    pub music_cache_dir: PathBuf,
    pub numba_cache_dir: PathBuf,
}

/// The checkout this binary was built from, if it is still there (a developer's machine).
pub fn checkout() -> Option<PathBuf> {
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent()?;
    root.join("music").join("vo.py").is_file().then(|| root.to_path_buf())
}

pub fn read_file(path: &Path) -> (SettingsFile, Option<String>) {
    match std::fs::read_to_string(path) {
        Ok(text) => match serde_json::from_str(&text) {
            Ok(file) => (file, None),
            Err(e) => (SettingsFile::default(), Some(format!("{}: {e}", path.display()))),
        },
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => (SettingsFile::default(), None),
        Err(e) => (SettingsFile::default(), Some(format!("{}: {e}", path.display()))),
    }
}

/// `env` looks a variable up (empty counts as unset); `checkout` is the developer's repository, `app_data` the
/// installed app's own folder.
pub fn resolve(file: SettingsFile, env: &dyn Fn(&str) -> Option<String>, checkout: Option<&Path>, app_data: &Path) -> (PathBuf, EngineSettings) {
    let var = |name: &str| env(name).filter(|v| !v.trim().is_empty());
    let dir = |name: &str| var(name).map(PathBuf::from);
    let data_dir = dir("VO_DATA_DIR")
        .or(file.data_dir)
        .or_else(|| checkout.map(|c| c.join("app").join("public").join("data")))
        .unwrap_or_else(|| app_data.join("pieces"));
    let root = dir("VO_ENGINE_ROOT").or(file.engine.root).or_else(|| checkout.map(Path::to_path_buf));
    // in a checkout the engine's own default cache; an installed engine's folder is read-only
    let in_checkout = matches!((&root, checkout), (Some(r), Some(c)) if r == c);
    let music_cache_dir = dir("MUSIC_CACHE_DIR").or(file.engine.music_cache_dir).unwrap_or_else(|| match (&root, in_checkout) {
        (Some(r), true) => r.join("music").join(".cache"),
        _ => app_data.join("engine").join("cache"),
    });
    let numba_cache_dir = dir("NUMBA_CACHE_DIR").or(file.engine.numba_cache_dir).unwrap_or_else(|| music_cache_dir.join("numba"));
    let python = var("VO_PYTHON").or(file.engine.python).unwrap_or_else(|| "python".into());
    (data_dir, EngineSettings { python, root, music_cache_dir, numba_cache_dir })
}

pub fn load(config_dir: &Path, app_data: &Path) -> Settings {
    let path = config_dir.join("settings.json");
    let (file, file_error) = read_file(&path);
    let (data_dir, engine) = resolve(file, &|name| std::env::var(name).ok(), checkout().as_deref(), app_data);
    Settings { file: path, file_error, data_dir, engine }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn env<'a>(pairs: &'a [(&'a str, &'a str)]) -> impl Fn(&str) -> Option<String> + 'a {
        move |name| pairs.iter().find(|(k, _)| *k == name).map(|(_, v)| v.to_string())
    }

    #[test]
    fn a_checkout_serves_its_own_data_and_runs_its_own_engine() {
        let repo = Path::new("/repo");
        let (data, engine) = resolve(SettingsFile::default(), &env(&[]), Some(repo), Path::new("/appdata"));
        assert_eq!(data, repo.join("app").join("public").join("data"));
        assert_eq!(engine.root.as_deref(), Some(repo));
        assert_eq!(engine.python, "python");
        assert_eq!(engine.music_cache_dir, repo.join("music").join(".cache"));
        assert_eq!(engine.numba_cache_dir, repo.join("music").join(".cache").join("numba"));
    }

    #[test]
    fn an_installed_app_keeps_everything_in_its_app_data() {
        let app = Path::new("/appdata");
        let (data, engine) = resolve(SettingsFile::default(), &env(&[]), None, app);
        assert_eq!(data, app.join("pieces"));
        assert_eq!(engine.root, None);
        assert_eq!(engine.music_cache_dir, app.join("engine").join("cache"));
        assert_eq!(engine.numba_cache_dir, app.join("engine").join("cache").join("numba"));
        // an engine it was pointed to is not a checkout: its caches still go to app data
        let file: SettingsFile = serde_json::from_str(r#"{"engine": {"root": "/opt/engine", "python": "/opt/py/python"}}"#).unwrap();
        let (_, engine) = resolve(file, &env(&[]), None, app);
        assert_eq!(engine.root.as_deref(), Some(Path::new("/opt/engine")));
        assert_eq!(engine.python, "/opt/py/python");
        assert_eq!(engine.music_cache_dir, app.join("engine").join("cache"));
    }

    #[test]
    fn the_file_beats_the_defaults_and_the_environment_beats_the_file() {
        let file = || -> SettingsFile {
            serde_json::from_str(r#"{"dataDir": "/file/data", "engine": {"musicCacheDir": "/file/cache", "numbaCacheDir": "/file/numba"}}"#).unwrap()
        };
        let (data, engine) = resolve(file(), &env(&[]), Some(Path::new("/repo")), Path::new("/appdata"));
        assert_eq!(data, Path::new("/file/data"));
        assert_eq!(engine.music_cache_dir, Path::new("/file/cache"));
        assert_eq!(engine.numba_cache_dir, Path::new("/file/numba"));
        let vars = [("VO_DATA_DIR", "/env/data"), ("MUSIC_CACHE_DIR", "/env/cache"), ("VO_PYTHON", "py312"), ("VO_ENGINE_ROOT", "/env/engine"), ("NUMBA_CACHE_DIR", " ")];
        let (data, engine) = resolve(file(), &env(&vars), Some(Path::new("/repo")), Path::new("/appdata"));
        assert_eq!(data, Path::new("/env/data"));
        assert_eq!(engine.music_cache_dir, Path::new("/env/cache"));
        assert_eq!(engine.numba_cache_dir, Path::new("/file/numba")); // a blank variable is not set
        assert_eq!(engine.python, "py312");
        assert_eq!(engine.root.as_deref(), Some(Path::new("/env/engine")));
    }

    #[test]
    fn a_shared_music_cache_takes_the_numba_cache_along() {
        let (_, engine) = resolve(SettingsFile::default(), &env(&[("MUSIC_CACHE_DIR", "/shared/cache")]), Some(Path::new("/repo")), Path::new("/appdata"));
        assert_eq!(engine.numba_cache_dir, Path::new("/shared/cache").join("numba"));
    }

    #[test]
    fn a_missing_file_is_fine_and_a_broken_one_is_reported() {
        let dir = std::env::temp_dir().join(format!("vo-shell-settings-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let (_, err) = read_file(&dir.join("none.json"));
        assert_eq!(err, None);
        std::fs::write(dir.join("settings.json"), "{ not json").unwrap();
        let (file, err) = read_file(&dir.join("settings.json"));
        assert!(err.is_some() && file.data_dir.is_none());
        std::fs::write(dir.join("settings.json"), r#"{"dataDir": "D:/pieces", "somethingNew": 1}"#).unwrap();
        let (file, err) = read_file(&dir.join("settings.json"));
        assert_eq!((file.data_dir.as_deref(), err), (Some(Path::new("D:/pieces")), None));
        let _ = std::fs::remove_dir_all(&dir);
    }
}
