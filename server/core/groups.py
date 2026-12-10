"""In-process group registry for the current prototype (not durable across restart)."""
groups = {}

def resolve(target):
    if target.startswith('group:'):
        return sorted(groups.get(target.split(':', 1)[1], set()))
    return [target]
