import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest

spec=importlib.util.spec_from_file_location('encoder_update',Path(__file__).resolve().parents[1]/'tools/update-synth-controls.py')
update=importlib.util.module_from_spec(spec);spec.loader.exec_module(update)


class SourceUpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve();self.app=self.root/'app';self.source=self.root/'source'
        self.release=self.app/'releases/original';self.release.mkdir(parents=True)
        files={'panel.py':b'value=1\n','bin/engine':b'original engine bytes'}
        manifest=dict(format=1,app='example',files={n:update.digest(d) for n,d in files.items()})
        manifest['identity']=update.digest(json.dumps(manifest,sort_keys=True).encode())
        for name,data in files.items():
            p=self.release/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
        (self.release/'bundle.json').write_text(json.dumps(manifest))
        (self.app/'current').symlink_to('releases/original')
        (self.app/'userdata').mkdir();(self.app/'userdata/preset').write_bytes(b'owner preset')
        (self.app/'gr2-app.json').write_bytes(b'owner manifest')
        (self.source/'target').mkdir(parents=True);(self.source/'tools').mkdir()
        (self.source/'target/panel.py').write_bytes(b'value=2\n')
        (self.source/'target/encoder_response.py').write_bytes(b'API_VERSION=1\n')
        descriptor=dict(format=1,app='example',files={
            'panel.py':dict(source='target/panel.py',previous_sha256=update.digest(files['panel.py'])),
            'encoder_response.py':dict(source='target/encoder_response.py',previous_sha256=None)})
        (self.source/'tools/encoder-update.json').write_text(json.dumps(descriptor))
        self.archive=self.root/'controls.tar.gz';update.pack(self.source,self.archive)
    def test_update_is_atomic_idempotent_and_preserves_native_engine_and_user_data(self):
        identity=update.install(self.archive,self.app);current=(self.app/'current').resolve()
        self.assertEqual(current,self.app/'releases'/identity)
        self.assertEqual((current/'panel.py').read_bytes(),b'value=2\n')
        self.assertEqual((self.release/'panel.py').read_bytes(),b'value=1\n')
        self.assertEqual((current/'bin/engine').read_bytes(),b'original engine bytes')
        self.assertEqual((self.app/'userdata/preset').read_bytes(),b'owner preset')
        self.assertEqual((self.app/'gr2-app.json').read_bytes(),b'owner manifest')
        self.assertEqual(update.install(self.archive,self.app),identity)
    def test_modified_installation_is_rejected_without_switching_releases(self):
        (self.release/'panel.py').write_bytes(b'owner changes\n')
        with self.assertRaisesRegex(ValueError,'Installed file was modified'):
            update.install(self.archive,self.app)
        self.assertEqual((self.app/'current').resolve(),self.release)
    def test_different_application_is_rejected(self):
        plan,data=update.read_update(self.archive);plan['app']='other'
        self.repack(plan,data)
        with self.assertRaisesRegex(ValueError,'Wrong application'):
            update.install(self.archive,self.app)
    def repack(self,plan,data):
        data['update.json']=json.dumps(plan).encode()
        with tarfile.open(self.archive,'w:gz') as archive:
            for name,value in data.items():
                item=tarfile.TarInfo(name);item.size=len(value);archive.addfile(item,io.BytesIO(value))
    def test_corrupt_update_is_rejected(self):
        plan,data=update.read_update(self.archive);data['files/panel.py']=b'value=999\n';self.repack(plan,data)
        with self.assertRaisesRegex(ValueError,'Corrupt source update'):
            update.install(self.archive,self.app)
    def test_archive_path_escape_is_rejected(self):
        with tarfile.open(self.archive,'w:gz') as archive:
            item=tarfile.TarInfo('../escape');item.size=1;archive.addfile(item,io.BytesIO(b'x'))
        with self.assertRaisesRegex(ValueError,'Unsafe source update member'):
            update.read_update(self.archive)
    def test_existing_engine_corruption_is_detected(self):
        (self.release/'bin/engine').write_bytes(b'broken engine')
        with self.assertRaisesRegex(ValueError,'Installed file was modified'):
            update.install(self.archive,self.app)
    def test_corresponding_sources_are_updated_when_bundled(self):
        old=json.loads((self.release/'bundle.json').read_text());old.pop('identity')
        (self.release/'source/target').mkdir(parents=True)
        (self.release/'source/target/panel.py').write_bytes(b'value=1\n')
        old['files']['source/target/panel.py']=update.digest(b'value=1\n')
        old['identity']=update.digest(json.dumps(old,sort_keys=True).encode())
        (self.release/'bundle.json').write_text(json.dumps(old))
        update.install(self.archive,self.app);current=(self.app/'current').resolve()
        self.assertEqual((current/'source/target/panel.py').read_bytes(),b'value=2\n')
        self.assertEqual((current/'source/target/encoder_response.py').read_bytes(),b'API_VERSION=1\n')
