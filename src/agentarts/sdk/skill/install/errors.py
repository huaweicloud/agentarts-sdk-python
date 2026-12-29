"""Internal control-flow errors for SDK-controlled installation."""


class InstallActionError(RuntimeError):
    """A remote action failed with a definite outcome."""


class UncertainActionError(InstallActionError):
    """A remote action finished without a confirmable outcome."""


class InstallCancelled(RuntimeError):
    """Stop workflow progression because cancellation was requested or confirmed."""
