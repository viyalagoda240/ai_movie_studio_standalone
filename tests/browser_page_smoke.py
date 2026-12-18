"""Optional local Chromium integration test. Requires playwright + Chromium outside app containers."""
import os, shutil, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from studio.common import write

def main():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp); ids=['proj_'+c*32 for c in ('a','b')]
        for i,pid in enumerate(ids):
            p=root/'Projects'/pid
            write(p/'project.json',{'project_id':pid,'movie_title':f'Test movie {i+1}','created_at':f'2026-01-0{i+1}','stages':{'01_drive_and_upload':'completed'}})
            write(p/'settings.json',{'languages':['si-LK'],'mode':'recap'})
            write(p/'job.json',{'state':'running','stage':'05_gemini_movie_analysis'})
            (p/'worker.log').write_text(f'Test log {i+1}\n',encoding='utf-8')
        env={**os.environ,'STUDIO_DATA':tmp}; port=18761; base=f'http://127.0.0.1:{port}'
        proc=subprocess.Popen([sys.executable,'-m','uvicorn','studio.api:app','--host','127.0.0.1','--port',str(port)],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            for _ in range(50):
                try:
                    urllib.request.urlopen(base,timeout=1).close();break
                except OSError:time.sleep(.1)
            with sync_playwright() as pw:
                executable=shutil.which('chromium') or shutil.which('chromium-browser')
                browser=pw.chromium.launch(headless=True,executable_path=executable,args=['--no-sandbox'])
                context=browser.new_context(permissions=['clipboard-read','clipboard-write'])
                page=context.new_page();errors=[];page.on('pageerror',lambda err:errors.append(str(err)))
                def visible(route):
                    expect(page.locator(f'#page-{route}')).to_be_visible()
                    for other in ('projects','gemini','processing'):
                        if other!=route:expect(page.locator(f'#page-{other}')).to_be_hidden()
                    expect(page.locator(f'nav [data-route="{route}"]')).to_have_attribute('aria-current','page')
                    assert page.url.split('#')[0]==base+'/'+route
                page.goto(base);visible('projects');expect(page.get_by_text('Test movie 1',exact=True)).to_be_visible()
                page.locator('nav [data-route="gemini"]').click();visible('gemini');expect(page.locator('#gemini-monitor')).to_contain_text('Worker offline')
                page.locator('nav [data-route="processing"]').click();visible('processing');expect(page.locator('#details')).to_be_hidden()
                page.locator('#processing-project').select_option(ids[0]);expect(page.locator('#detailtitle')).to_have_text('Test movie 1')
                page.locator('#details summary').click();expect(page.locator('#log')).to_have_text('Test log 1\n');page.locator('#copylog').click();assert page.evaluate('navigator.clipboard.readText()')=='Test log 1\n'
                page.locator('#clearlog').click();expect(page.locator('#log')).to_be_empty()
                (root/'Projects'/ids[0]/'worker.log').write_text('Test log 1\nNew line\n',encoding='utf-8')
                page.locator('nav [data-route="gemini"]').click();visible('gemini');page.go_back();visible('processing');expect(page.locator('#log')).to_have_text('New line\n',timeout=10000)
                page.reload();visible('processing');expect(page.locator('#detailtitle')).to_have_text('Test movie 1');page.locator('#details summary').click();expect(page.locator('#log')).to_have_text('New line\n')
                page.locator('#processing-project').select_option(ids[1]);expect(page.locator('#log')).to_have_text('Test log 2\n')
                page.locator('#processing-project').select_option(ids[0]);expect(page.locator('#log')).to_have_text('New line\n');page.locator('#restorelog').click();expect(page.locator('#log')).to_have_text('Test log 1\nNew line\n')
                page.locator('nav [data-route="projects"]').click();visible('projects');page.get_by_text('Test movie 2',exact=True).click();visible('processing');expect(page.locator('#detailtitle')).to_have_text('Test movie 2')
                page.goto(base+'/gemini');visible('gemini');page.goto(base+'/#details');visible('processing');expect(page.locator('#detailtitle')).to_have_text('Test movie 2')
                page.set_viewport_size({'width':390,'height':844});expect(page.locator('nav [data-route="projects"]')).to_be_visible();page.locator('nav [data-route="projects"]').click();visible('projects');expect(page.locator('#create')).to_be_visible()
                assert not errors,errors
                browser.close()
                print('PASS: direct URLs, three exclusive pages, active navigation, Back, reload, project selection, clipboard, clear/restore, new log entries, mobile navigation, legacy links')
        finally:
            proc.terminate();proc.wait(timeout=10)
if __name__=='__main__':main()
