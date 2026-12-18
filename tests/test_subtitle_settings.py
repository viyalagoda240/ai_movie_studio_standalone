"""Subtitle overlay settings API regression checks (no Gemini calls)."""
import tempfile, unittest, os
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from studio import api, common, worker

class SubtitleSettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name)/'Projects'
        for module in (api,common):
            p=patch.object(module,'PROJECTS',root);p.start();self.addCleanup(p.stop)
        self.client=TestClient(api.app)
    def upload(self,**kw):
        data={'title':'Fixture','text_model':'test-model','rights_confirmed':'true','rights_basis':'Synthetic sample',**kw}
        r=self.client.post('/api/projects',data=data,files={'movie':('sample.mp4',b'fixture','video/mp4')})
        self.assertEqual(r.status_code,201,r.text)
        pid=r.json()['id'];return common.project_dir(pid),r.json()
    def update(self,p,value):
        return self.client.post(f'/api/projects/{p.name}/subtitle-settings',data={'burn_subtitles':value})
    def mark(self,p,state,completed_through):
        pr=common.read(p/'project.json');pr['stages']={name:'completed' for name,_ in common.STAGES[:completed_through]};common.write(p/'project.json',pr)
        worker.set_job(p,state=state,error=None)
    def test_new_project_off(self):
        p,d=self.upload(burn_subtitles='false');self.assertIs(d['settings']['burn_subtitles'],False)
        self.assertIs(common.read(p/'settings.json')['burn_subtitles'],False)
    def test_default_on(self):
        p,d=self.upload();self.assertIs(d['settings']['burn_subtitles'],True)
    def test_stopped_save_and_resume(self):
        p,d=self.upload();self.mark(p,'failed',9)
        r=self.update(p,'false');self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['job']['state'],'failed')
        self.assertIs(r.json()['settings']['burn_subtitles'],False)
        self.assertEqual(common.read(p/'project.json')['stages']['09_subtitle_alignment'],'completed')
        self.assertEqual(self.client.post(f'/api/projects/{p.name}/resume').json()['job']['state'],'queued')
    def test_active_changes_rejected(self):
        p,d=self.upload()
        for state in ('queued','running'):
            worker.set_job(p,state=state)
            self.assertEqual(self.update(p,'false').status_code,409)
            self.assertIs(common.read(p/'settings.json')['burn_subtitles'],True)
    def test_completed_rerender_only_final_stages_and_preserve_files(self):
        p,d=self.upload();self.mark(p,'completed',11)
        old=p/'renders'/'old.mp4';old.write_bytes(b'old render')
        r=self.update(p,'false');self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['job']['state'],'queued')
        pr=common.read(p/'project.json');self.assertTrue(all(pr['stages'][n]=='completed' for n,_ in common.STAGES[:9]));self.assertTrue(all(pr['stages'][n]=='pending' for n,_ in common.STAGES[9:]));self.assertEqual(old.read_bytes(),b'old render')
        called=[]
        def fake(p,name):
            called.append(name);pr=common.read(p/'project.json');pr['stages'][name]='completed';common.write(p/'project.json',pr)
        with patch.object(worker,'run_stage',side_effect=fake),patch.dict(os.environ,{'GEMINI_API_KEY':'test-key'},clear=True):
            worker.run_project(p)
        self.assertEqual(called,[n for n,_ in common.STAGES[9:]])
        self.assertEqual(common.read(p/'job.json')['state'],'completed')
    def test_completed_no_change_no_queue(self):
        p,d=self.upload();self.mark(p,'completed',11);r=self.update(p,'true');self.assertEqual(r.json()['job']['state'],'completed');self.assertEqual(r.json()['progress'],100)
    def test_invalid_value_and_cross_origin(self):
        p,d=self.upload();self.mark(p,'failed',9);self.assertEqual(self.update(p,'bad').status_code,422)
        self.assertEqual(self.client.post(f'/api/projects/{p.name}/subtitle-settings',data={'burn_subtitles':'false'},headers={'origin':'https://evil.test'}).status_code,403)
    def test_project_isolation(self):
        a,_=self.upload();b,_=self.upload();self.mark(a,'interrupted',8);self.update(a,'false');self.assertIs(common.read(b/'settings.json')['burn_subtitles'],True)
    def test_ui_options(self):
        text=self.client.get('/processing').text
        self.assertIn('id="subtitle-mode"',text);self.assertIn('id="subtitle-save"',text);self.assertIn('Off — clean video, separate SRT only',text)
if __name__=='__main__':unittest.main()
