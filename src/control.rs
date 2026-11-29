//! Cooperative cancellation and deadlines, shared by CLI and future agent adapters.
use crate::Error;
pub use crate::limits::control::MAX_TIMEOUT_MS;
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};
use std::{
    path::PathBuf,
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
    time::{Duration, Instant},
};

// Used only in a dedicated publication-test subprocess.
#[cfg(test)]
pub(crate) static TEST_DEADLINE_CLOCK: std::sync::OnceLock<std::sync::Mutex<Instant>> =
    std::sync::OnceLock::new();

fn deadline_now() -> Instant {
    #[cfg(test)]
    if let Some(clock) = TEST_DEADLINE_CLOCK.get() {
        return *clock.lock().unwrap();
    }
    Instant::now()
}

#[derive(Clone, Debug, Default, Deserialize, Serialize, JsonSchema)]
#[serde(default, deny_unknown_fields)]
pub struct Options {
    pub timeout_ms: Option<u64>,
    pub cancel_file: Option<PathBuf>,
}
#[derive(Clone, Default)]
pub struct Control {
    cancelled: Arc<AtomicBool>,
    deadline: Option<Instant>,
    cancel_files: Vec<PathBuf>,
    workspace: Option<crate::workspace::Workspace>,
    hooks: Option<Arc<dyn JobHooks>>,
    native_staging: crate::sample_store::private::Budget,
}
pub(crate) trait PublicationPermit {
    fn committed(&mut self, result: &serde_json::Value) -> Result<(), Error>;
}
pub(crate) trait JobHooks: Send + Sync {
    fn progress(&self, phase: &'static str, completed: u64, total: Option<u64>);
    fn before_publication(
        &self,
        already_published: bool,
        control: &Control,
    ) -> Result<Box<dyn PublicationPermit>, Error>;
}
impl Control {
    pub(crate) fn native_staging(&self) -> &crate::sample_store::private::Budget {
        &self.native_staging
    }
    pub(crate) fn workspace_root(&self) -> Option<PathBuf> {
        self.workspace.as_ref().map(|w| w.root().to_owned())
    }
    #[cfg(windows)]
    pub(crate) fn for_job(
        timeout_ms: u64,
        workspace: Option<&crate::workspace::Workspace>,
        hooks: Arc<dyn JobHooks>,
    ) -> Self {
        Self {
            deadline: Some(deadline_now() + Duration::from_millis(timeout_ms)),
            workspace: workspace.cloned(),
            hooks: Some(hooks),
            ..Default::default()
        }
    }
    pub(crate) fn progress(&self, phase: &'static str, completed: u64, total: Option<u64>) {
        if let Some(hooks) = &self.hooks {
            hooks.progress(phase, completed, total);
        }
    }
    pub(crate) fn publication_permit(
        &self,
        already_published: bool,
    ) -> Result<Option<Box<dyn PublicationPermit>>, Error> {
        self.hooks
            .as_ref()
            .map(|h| h.before_publication(already_published, self))
            .transpose()
    }
    pub(crate) fn check_path(&self, path: &std::path::Path) -> Result<(), Error> {
        if let Some(workspace) = &self.workspace {
            workspace.resolve(path)?;
        }
        Ok(())
    }
    pub(crate) fn has_workspace(&self) -> bool {
        self.workspace.is_some()
    }

    pub(crate) fn in_workspace(&self, workspace: Option<&crate::workspace::Workspace>) -> Self {
        let mut control = self.clone();
        if let Some(workspace) = workspace {
            control.workspace = Some(workspace.clone());
        }
        control
    }

    pub(crate) fn check_resource_paths(
        &self,
        resources: &crate::sessions::Resources,
    ) -> Result<(), Error> {
        for root in resources.paths() {
            crate::sessions::require_local_binding(root)?;
            if let Some(workspace) = &self.workspace {
                workspace.resolve(root)?;
            }
        }
        Ok(())
    }
    pub fn new(options: &Options) -> Result<Self, Error> {
        Self::default().scoped(options)
    }
    pub fn scoped(&self, options: &Options) -> Result<Self, Error> {
        if options.timeout_ms.is_some_and(|ms| ms > MAX_TIMEOUT_MS) {
            return Err(Error::new(
                "INVALID_REQUEST",
                format!("Timeout must be in 0..={MAX_TIMEOUT_MS} milliseconds"),
            ));
        }
        if let Some(path) = &options.cancel_file {
            crate::assets::absolute(path)?;
            if path.as_os_str().len() > crate::limits::paths::MAX_PATH_UNITS {
                return Err(Error::new(
                    "RESOURCE_LIMIT",
                    "Cancellation path is too long",
                ));
            }
        }
        let mut cancel_files = self.cancel_files.clone();
        if let Some(path) = &options.cancel_file
            && !cancel_files.contains(path)
        {
            cancel_files.push(path.clone());
        }
        if cancel_files.len() > crate::limits::control::MAX_CANCEL_FILES {
            return Err(Error::new(
                "RESOURCE_LIMIT",
                format!(
                    "At most {} scoped cancellation markers are supported",
                    crate::limits::control::MAX_CANCEL_FILES
                ),
            ));
        }
        let requested = options
            .timeout_ms
            .map(|ms| deadline_now() + Duration::from_millis(ms));
        let deadline = match (self.deadline, requested) {
            (Some(a), Some(b)) => Some(a.min(b)),
            (a, b) => a.or(b),
        };
        Ok(Self {
            cancelled: self.cancelled.clone(),
            deadline,
            cancel_files,
            workspace: self.workspace.clone(),
            hooks: self.hooks.clone(),
            native_staging: self.native_staging.clone(),
        })
    }

    pub fn is_cancelled(&self) -> bool {
        self.cancelled.load(Ordering::Acquire)
    }
    pub fn cancel(&self) {
        self.cancelled.store(true, Ordering::Release);
    }
    pub fn check(&self) -> Result<(), Error> {
        let marker = self
            .cancel_files
            .iter()
            .map(|p| p.try_exists())
            .collect::<Result<Vec<_>, _>>()
            .map_err(|_| Error::new("IO_ERROR", "Unable to inspect cancellation marker"))?
            .into_iter()
            .any(|v| v);
        if self.cancelled.load(Ordering::Acquire) || marker {
            return Err(Error::new(
                "CANCELLED",
                "Operation cancelled before publication",
            ));
        }
        if self.deadline.is_some_and(|t| deadline_now() >= t) {
            return Err(Error::new(
                "TIMEOUT",
                "Operation deadline reached before publication",
            ));
        }
        Ok(())
    }
}
