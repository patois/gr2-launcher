"""Launcher-local favourites and order, independent of application manifests."""
import json
import copy
import os
import re
import tempfile


def valid_ids(values):
    return (isinstance(values, list) and len(values) <= 1024 and
            all(isinstance(v, str) and re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,63}', v)
                and v not in ('stock', 'tools', 'back') for v in values))


class Favourites:
    def __init__(self, path):
        self.path = path
        self.ids = set()
        self.order = []
        self.error = ''
        try:
            if path.stat().st_size > 150000:
                raise ValueError('Preferences too large')
            data = json.loads(path.read_text())
            if isinstance(data, list):data = dict(favourites=data, order=[])
            if (not isinstance(data, dict) or set(data) != {'favourites', 'order'} or
                    not valid_ids(data['favourites']) or not valid_ids(data['order'])):
                raise ValueError('Invalid preferences')
            self.ids = set(data['favourites'])
            self.order = list(dict.fromkeys(data['order']))
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            self.error = 'COULD NOT READ PREFERENCES'

    def draft(self):
        draft=copy.copy(self)
        draft.ids=set(self.ids);draft.order=list(self.order);draft.transient=True
        return draft

    def save(self, ids, order):
        if len(ids) > 1024 or len(order) > 1024:
            self.error = 'PREFERENCES LIMIT REACHED'
            return False
        if getattr(self,'transient',False):
            self.ids=set(ids);self.order=list(order);self.error=''
            return True
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', dir=self.path.parent,
                                             prefix='.favourites-', delete=False) as stream:
                temporary = stream.name
                stream.write(json.dumps(dict(favourites=sorted(ids), order=order)) + '\n')
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        except OSError:
            self.error = 'COULD NOT SAVE PREFERENCES'
            return False
        finally:
            if temporary is not None:
                try:os.unlink(temporary)
                except FileNotFoundError:pass
        self.ids, self.order = ids, order
        self.error = ''
        return True

    def toggle(self, identity):
        return self.save(self.ids ^ {identity}, self.order)

    def move(self, identity, target, after, apps):
        apps = list(apps)
        available = {app.id for app in apps}
        if (identity not in available or target not in available or identity == target or
                (identity in self.ids) != (target in self.ids) or type(after) is not bool):
            return False
        # Unranked entries retain the normal catalog order.
        order = self.order + [app['id'] for app in self.catalog(apps) if app['id'] not in self.order]
        order.remove(identity)
        order.insert(order.index(target) + int(after), identity)
        return self.save(self.ids, order)

    def catalog(self, apps):
        rank = {identity: i for i, identity in enumerate(self.order)}
        return [dict(app.public(), favourite=app.id in self.ids) for app in
                sorted(apps, key=lambda app: (app.id not in self.ids, rank.get(app.id, 1024)))]
