import os, tempfile, subprocess, io, json, shutil
from pathlib import Path
import unittest
from unittest.mock import patch

TMP=tempfile.TemporaryDirectory()
os.environ['STUDIO_DATA']=str(Path(TMP.name)/'data')
from fastapi.testclient import TestClient
from studio.api import app
from studio.common import DATA,project_dir,read,write,STAGES
from studio import worker

class StudioTests(unittest.TestCase):
    def setUp(self):self.client=TestClient(app)
    def upload(self,content=b'fake-video',**overrides):
        data={'title':'Test movie','mode':'recap','language':'both','text_model':'gemini-test','rights_confirmed':'true','rights_basis':'Synthetic fixture','resolution':'720'};data.update(overrides)
        return self.client.post('/api/projects',data=data,files={'movie':('test.mp4',content,'video/mp4')})
    def test_upload_and_resume(self):
        r=self.upload();self.assertEqual(r.status_code,201,r.text);d=r.json();p=project_dir(d['id']);self.assertEqual((p/'source/movie.mp4').read_bytes(),b'fake-video');self.assertEqual(d['job']['state'],'queued');self.assertEqual(self.client.post('/api/projects/'+d['id']+'/resume').status_code,409)
        worker.set_job(p,state='failed',error='quota');self.assertEqual(self.client.post('/api/projects/'+d['id']+'/resume').json()['job']['state'],'queued')
        self.assertEqual(self.client.get('/api/projects/'+d['id']+'/asset',params={'path':'settings.json'}).status_code,404)
    def test_rights_and_origin(self):
        self.assertEqual(self.upload(rights_confirmed='false').status_code,400)
        self.assertEqual(self.client.get('/',headers={'host':'evil.test'}).status_code,403)
        self.assertEqual(self.client.post('/api/projects',headers={'origin':'https://evil.test'}).status_code,403)
    def test_asset_whitelist(self):
        d=self.upload().json();p=project_dir(d['id']);(p/'renders/test.mp4').write_bytes(b'1234567890')
        write(p/'exports/export_manifest.json',{'status':'completed','parts':[{'key':'en/part_001','assets':{'video':{'path':'renders/test.mp4'}}}]})
        url='/api/projects/'+d['id']+'/asset';self.assertEqual(self.client.get(url,params={'path':'renders/test.mp4'},headers={'Range':'bytes=2-4'}).content,b'345')
        self.assertEqual(self.client.get(url,params={'path':'../../settings.json'}).status_code,404)
    def test_worker_resume_and_order(self):
        p=project_dir(self.upload().json()['id']);called=[]
        def fake(p,name):
            called.append(name)
            if name=='06_drafts':return
            pr=read(p/'project.json');pr['stages'][name]='completed';write(p/'project.json',pr)
        with patch.dict(os.environ,{'GEMINI_API_KEY':'test-key'}), patch.object(worker,'run_stage',side_effect=fake):
            worker.run_project(p);self.assertEqual(read(p/'job.json')['state'],'completed');self.assertEqual(called,['02_media_inspection','03_scene_detection','04_speech_recognition','05_gemini_movie_analysis','06_drafts']+[x[0] for x in STAGES[5:]])
            called.clear();worker.run_project(p);self.assertFalse(called)
    @unittest.skipUnless(shutil.which('ffmpeg'),'FFmpeg unavailable')
    def test_real_media_stage(self):
        with tempfile.TemporaryDirectory() as td:
            movie=Path(td)/'sample.mp4'
            subprocess.run(['ffmpeg','-y','-loglevel','error','-f','lavfi','-i','color=c=blue:s=320x240:r=24:d=8','-f','lavfi','-i','sine=frequency=440:duration=8','-c:v','libx264','-c:a','aac','-shortest',str(movie)],check=True)
            p=project_dir(self.upload(movie.read_bytes()).json()['id']);worker.run_stage(p,'02_media_inspection');self.assertEqual(read(p/'project.json')['stages']['02_media_inspection'],'completed');self.assertTrue((p/'analysis/audio_16k_mono.wav').is_file());self.assertTrue((p/'analysis/media_manifest.json').is_file())
if __name__=='__main__':unittest.main()
