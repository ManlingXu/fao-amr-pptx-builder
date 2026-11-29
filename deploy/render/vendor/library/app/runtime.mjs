function createWorker(corpus,postings,assets,deck,publicOrigin){
  const library=createLibrary(corpus,postings);
  const getLibrary=()=>library;
  const prefix='/api/v1/';
  function staticFile(route,status=200,head=false){
    const item=assets[route];
    if(!item)return null;
    const [type,data,encoding]=item;
    const body=head?null:encoding==='base64'?Uint8Array.from(atob(data),c=>c.charCodeAt(0)):data;
    return new Response(body,{status,headers:{'content-type':type,'x-content-type-options':'nosniff','referrer-policy':'strict-origin-when-cross-origin','cache-control':'public, max-age=120'}});
  }
  async function handle(req) {
    const incoming=new URL(req.url);
    const url=['127.0.0.1','localhost','[::1]'].includes(incoming.hostname)?incoming:new URL(incoming.pathname+incoming.search,publicOrigin);
    const path=url.pathname;
    if(req.method==='OPTIONS')return new Response(null,{status:204,headers:{
      'access-control-allow-methods':'GET, POST, HEAD, OPTIONS','access-control-allow-headers':'Content-Type, Accept, MCP-Protocol-Version, MCP-Method, MCP-Name, MCP-Session-Id, Last-Event-ID',
      'access-control-max-age':'1800'}});
    if(path==='/mcp'||path==='/api/mcp')return mcp(req,url,getLibrary,deck,corpus);
    if(path.startsWith(prefix+'deck')){
      const deckResponse=await deck.buildDeckRoute(req,url,corpus);
      if(deckResponse)return deckResponse;
    }
    if(!['GET','HEAD'].includes(req.method))return json({error:'Method not allowed.'},405,{Allow:'GET, HEAD, OPTIONS'});
    if(path==='/openapi.json'||path==='/openapi-v2.json')return json(openApi(url.origin,path==='/openapi.json'?'3':'2',deck));
    if(path==='/mcp-connector.swagger.json')return json(mcpSwagger(url.origin));
    if(path==='/api/health')return json({status:'ok',schemaVersion:corpus.schemaVersion});
    if(path.startsWith(prefix)){
      const args=Object.fromEntries(url.searchParams),suffix=path.slice(prefix.length);
      const operations={search:'searchPages',sources:'listSources',verify:'verifyEvidence',assess:'assessEvidenceCoverage',coverage:'getCoverage'};
      let name=operations[suffix];
      if(!name){const hit=suffix.match(/^sources\/([^/]+)(?:\/pages\/(\d+))?$/);
        if(hit){args.sourceId=decodeURIComponent(hit[1]);if(hit[2]){name='getSourcePage';args.page=hit[2];}else name='getSource';}}
      if(!readTools.some(([toolName])=>toolName===name))return json({error:'Unknown library operation.'},404);
      return json(getLibrary().run(name,args,url.origin));
    }
    const isHead=req.method==='HEAD';
    if(Object.hasOwn(assets,path))return staticFile(path,200,isHead);
    const index=path.replace(/\/?$/,'/')+'index.html';
    if(Object.hasOwn(assets,index))return staticFile(index,200,isHead);
    return staticFile('/404.html',404,isHead)||json({error:'Page not found.'},404);
  }
  return {async fetch(req){
    let res;try{res=await handle(req);}catch(e){res=json({error:e.status?e.message:'Request could not be completed.'},e.status||500);}
    const headers=new Headers(res.headers);headers.set('access-control-allow-origin','*');
    headers.set('access-control-expose-headers','Content-Disposition, Content-Type, MCP-Protocol-Version');
    return new Response(req.method==='HEAD'?null:res.body,{status:res.status,statusText:res.statusText,headers});
  }};
}
