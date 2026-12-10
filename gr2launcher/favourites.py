"""Launcher-local preferences, independent of application manifests."""
import json
import os
import re
import tempfile


class Favourites:
    def __init__(self, path):
        self.path = path
        self.ids = set()
        self.error = ''
        try:
            if path.stat().st_size > 65536:
                raise ValueError('Preferences too large')
            data = json.loads(path.read_text())
            if (not isinstance(data, list) or len(data) > 1024 or
                    not all(isinstance(v, str) and re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,63}', v)
                            and v not in ('stock', 'tools', 'back') for v in data)):
                raise ValueError('Invalid favourites')
            self.ids = set(data)
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            self.error = 'COULD NOT READ FAVOURITES'

    def toggle(self, identity):
        updated = self.ids ^ {identity}
        if len(updated) > 1024:
            self.error = 'FAVOURITES LIMIT REACHED'
            return False
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', dir=self.path.parent,
                                             prefix='.favourites-', delete=False) as stream:
                temporary = stream.name
                stream.write(json.dumps(sorted(updated)) + '\n')
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        except OSError:
            self.error = 'COULD NOT SAVE FAVOURITES'
            return False
        finally:
            if temporary is not None and os.path.exists(temporary):
                os.unlink(temporary)
        self.ids = updated
        self.error = ''
        return True

    def catalog(self, apps):
        return [dict(app.public(), favourite=app.id in self.ids) for app in apps]
