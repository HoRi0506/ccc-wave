"""Path-only exclusions for lightweight workers; never inspect file contents."""
from pathlib import Path
import re

_TOKENS = frozenset((
    'auth', 'authentication', 'authorization', 'oauth',
    'password', 'passwords', 'secret', 'secrets',
    'credential', 'credentials', 'permission', 'permissions',
    'security', 'recovery', 'rollback', 'migration', 'migrations',
    'crypto', 'payment', 'payments',
))
_SEPARATORS = re.compile(r'[\W_]+')


def _sensitive(path):
    for component in path.parts:
        if _TOKENS.intersection(_SEPARATORS.split(component.lower())):
            return True
    basename = path.name.lower()
    return (basename == '.env' or basename.startswith('.env.')
            or basename.endswith(('.pem', '.key')))


def has_sensitive_paths(names, root):
    """Check logical and resolved root-relative paths.

    Paths that cannot be expressed relative to the root also block lightweight
    routing. Filesystem errors propagate, as they do in the caller's checks.
    Absolute logical paths may reach the root through a symlinked ancestor;
    exclude that entire root prefix without discarding components inside it.
    """
    base = Path(root).resolve()
    for name in names:
        logical = Path(name)
        if logical.is_absolute():
            for ancestor in reversed(logical.parents):
                if ancestor.resolve() == base:
                    logical = logical.relative_to(ancestor)
                    break
            else:
                return True
        try:
            resolved = (base / name).resolve().relative_to(base)
        except ValueError:
            return True
        if _sensitive(logical) or _sensitive(resolved):
            return True
    return False
