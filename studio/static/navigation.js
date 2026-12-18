// Real page URLs with one persistent browser shell. No processing state is reset on navigation.
(()=>{
  const pages={
    projects:{path:'/projects',title:'Projects',eyebrow:'PRODUCTION WORKSPACE',description:'Create a movie project or open an existing one.'},
    gemini:{path:'/gemini',title:'Gemini API manager',eyebrow:'API OBSERVABILITY',description:'Monitor credentials, token usage and request history.'},
    processing:{path:'/processing',title:'Processing & exports',eyebrow:'PRODUCTION WORKSPACE',description:'Track processing stages, inspect logs and download finished videos.'}
  };
  const legacy={create:'projects',projects:'projects',gemini:'gemini',details:'processing'};
  let current=null;
  function render(page,hash=''){
    const config=pages[page];
    document.querySelectorAll('[data-page]').forEach(n=>{n.hidden=n.dataset.page!==page});
    document.querySelectorAll('nav [data-route]').forEach(n=>{if(n.dataset.route===page)n.setAttribute('aria-current','page');else n.removeAttribute('aria-current')});
    document.getElementById('page-title').textContent=config.title;
    document.getElementById('page-eyebrow').textContent=config.eyebrow;
    document.getElementById('page-description').textContent=config.description;
    document.title=config.title+' · AI Movie Studio';
    if(current!==page)window.scrollTo(0,0);
    current=page;
    if(page==='projects'&&hash==='#create')document.getElementById('create').scrollIntoView({behavior:'smooth',block:'start'});
  }
  function fromLocation(){
    const path=location.pathname.replace(/\/$/,'')||'/';
    const fragment=location.hash.slice(1);
    const old=path==='/'&&Object.hasOwn(legacy,fragment)?legacy[fragment]:null;
    const page=old||Object.keys(pages).find(k=>pages[k].path===path)||'projects';
    const hash=page==='projects'&&location.hash==='#create'?'#create':'';
    const url=pages[page].path+hash;
    if(location.pathname+location.hash!==url)history.replaceState(null,'',url);
    render(page,hash);
  }
  window.studioNavigate=(page,hash='')=>{
    if(!Object.hasOwn(pages,page))return;
    hash=page==='projects'&&hash==='#create'?'#create':'';
    const url=pages[page].path+hash;
    if(location.pathname+location.hash!==url)history.pushState(null,'',url);
    render(page,hash);
  };
  document.addEventListener('click',e=>{
    const a=e.target.closest('a[data-route]');
    if(!a||e.defaultPrevented||e.button!==0||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return;
    e.preventDefault();window.studioNavigate(a.dataset.route,new URL(a.href).hash);
  });
  window.addEventListener('popstate',fromLocation);
  fromLocation();
})();
