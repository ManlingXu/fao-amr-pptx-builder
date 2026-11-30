const txt=(description)=>({type:'string',description});
const num=(description,minimum=1,maximum=100000)=>({type:'integer',minimum,maximum,description});
const sourceId=txt('Stable, exact source ID returned by listSources or searchPages.'),
      page=num('Original one-based slide number in the publisher deck.'),
      limit=num('Number of records per response (default varies by operation).',1,50),
      offset=num('Zero-based offset. Continue with the previous nextOffset.',0,100000);
const locale=txt('Optional editorial-note language code, such as fr, es or ar. All translations represent the same original evidence.');
const readTools=[
  ['searchPages','Search original slide descriptions and checked multilingual notes. Use scope=evidence to limit results to separately checked notes. Source records link to the original presentation and page.',{
    q:txt('Question or terms in the user’s language, up to 500 characters.'),
    concepts:txt('Optional additional keywords, especially the country, animal and technical topic in a source language.'),
    scope:{type:'string',enum:['all','evidence'],description:'all includes original page descriptions and topic labels. evidence limits results to checked summaries.'},
    sourceId,locale,language:txt('Optional ISO language code of the original presentation, not the query.'),minYear:num('Earliest known publication year (inclusive).',1,9999),maxYear:num('Latest known publication year (inclusive).',1,9999),offset,limit},['q'],'/api/v1/search'],
  ['listSources','Browse the bibliographic catalog, including sources excluded from verified page indexing.',{q:txt('Optional substring of the title, publisher, source ID, topic or country.'),language:txt('Optional source language code.'),offset,limit},[],'/api/v1/sources'],
  ['getSource','Read a presentation overview and browse the descriptions attached to its original slide numbers.',{sourceId,offset,limit,locale},['sourceId'],'/api/v1/sources/{sourceId}'],
  ['getSourcePage','Read the description of one original slide or its previously checked summary, with available translations and source links.',{sourceId,page,locale},['sourceId','page'],'/api/v1/sources/{sourceId}/pages/{page}'],
  ['verifyEvidence','Verify that a source/page exists and optionally check a verbatim quote against its published editorial summary. This checks text attribution, not factual entailment.',{sourceId,page,evidenceId:txt('Optional claimed E-number such as E008.'),quote:txt('Optional verbatim excerpt from any published note translation, up to 1,400 characters.')},['sourceId','page'],'/api/v1/verify'],
  ['assessEvidenceCoverage','Assess whether checked notes contain the requested geography, time, species and metric. Search hits are listed separately. Supply specialist project names and required concepts when a question has several qualifiers.',{
    q:txt('User question in its original language.'),concepts:txt('Optional search concepts in a source language.'),
    countries:txt('Comma-separated required countries or ISO country codes.'),years:txt('Comma-separated required four-digit data years.'),species:txt('Comma-separated required animal groups.'),
    metric:txt('Required outcome, quantity or unit.'),requiredConcepts:txt('Comma-separated mandatory project names, entities, measures or literal phrases.'),
    limit:num('Maximum checked records returned in each array.',1,20)},['q'],'/api/v1/assess'],
  ['getCoverage','Report checked source files, slide positions, exclusions and editorial-note coverage.',{},[],'/api/v1/coverage']
];
function mcpSpecs(deck){
  return [...readTools.map(([name,description,properties,required])=>({name,description,
    inputSchema:{type:'object',properties,required,additionalProperties:false},annotations:{readOnlyHint:true,
      destructiveHint:false,idempotentHint:true,openWorldHint:false}})),...deck.deckTools];
}
const simple = type=>({type});
const s=simple('string'),i=simple('integer'),b=simple('boolean');
const obj=properties=>({type:'object',properties});
const array=items=>({type:'array',items});
const pageSchema=obj({sourceId:s,page:i,title:s,titleKind:s,sourceTitle:s,publisher:s,issued:s,language:s,
  url:s,sourceUrl:s,citationUrl:s,coverage:s,publisherFigure:obj({kind:s,url:s,credit:s,attribution:s,licenseUrl:s}),readingNote:obj({kind:s,text:s}),availableNoteLanguages:array(s),localizedNote:obj({language:s,title:s,summary:s,provenance:s}),tags:array(s),evidenceId:s,summary:s,titleZh:s,summaryZh:s,score:simple('number'),license:s,downloadUrl:s});
const sourceSchema=obj({id:s,title:s,overview:s,publisher:s,issued:s,language:s,country:s,sector:s,topic:s,url:s,downloadUrl:s,
  license:s,status:s,slideCount:i,availabilityNote:s,citationUrl:s,expectedSha256:s});
const paging={total:i,offset:i,limit:i,nextOffset:{type:'integer','x-nullable':true,description:'Next offset or null after the last record.'}};
const resultSchemas={
  searchPages:obj({query:s,concepts:s,scope:s,...paging,method:s,results:array(pageSchema),evidenceGuidance:s}),
  listSources:obj({...paging,results:array(sourceSchema)}),getSource:obj({source:sourceSchema,...paging,results:array(pageSchema)}),
  getSourcePage:pageSchema,
  verifyEvidence:obj({sourceId:s,page:i,pageExists:b,checkedSummaryAvailable:b,readingNoteAvailable:b,evidenceId:s,
    matchedLanguage:s,evidenceIdMatches:{type:'boolean','x-nullable':true},quoteProvided:b,quoteMatch:{type:'boolean','x-nullable':true},
    status:s,sourceUrl:s,citationUrl:s,interpretation:s}),
  assessEvidenceCoverage:obj({status:s,assessmentLevel:s,cannotAssertFactualEntailment:b,screenWarnings:array(s),mayUseCheckedNotes:b,question:s,reason:s,candidateCount:i,candidates:array(pageSchema),qualifiedEvidence:array(pageSchema),limits:s,
    requiredScopes:obj({countries:array(s),years:array(s),species:array(s),metrics:array(s),otherTopics:array(s),requiredConcepts:array(s),numericQuestion:b})}),
  getCoverage:obj({catalogSources:i,verifiedSources:i,verifiedSlides:i,listedPages:i,presentationOverviews:i,describedPages:i,liveIndexedOriginalPages:i,substantiveOriginalPages:i,reusablePublisherFigures:i,publisherFigureSources:i,checkedEvidencePages:i,excludedSources:i,verifiedAt:s,interpretation:s})
};
function openApi(origin,version,deck){
  const v2=version==='2', base=new URL(origin);const paths={};
  for(const [name,description,properties,required,path] of readTools){
    const parameters=Object.entries(properties).map(([key,schema])=>{
      const location=path.includes('{'+key+'}')?'path':'query';
      const {description:desc,...shape}=schema;
      return {name:key,in:location,required:required.includes(key),description:desc,...(v2?shape:{schema:shape})};
    });
    const payload=resultSchemas[name],resp=v2?{schema:payload}:{content:{'application/json':{schema:JSON.parse(JSON.stringify(payload).replaceAll('"x-nullable"','"nullable"'))}}};
    paths[path]={get:{operationId:name,summary:name.replace(/([A-Z])/g,' $1'),description,parameters,
      responses:{'200':{description:'Verified public library response.',...resp},'400':{description:'Check request parameters.'},'404':{description:'Source or page is unavailable.'}}}};
  }
  Object.assign(paths,deck.deckOpenApiPaths(origin,version));
  // Power Platform and schema validators consume binary responses as string/binary.
  if(v2)for(const operations of Object.values(paths))for(const operation of Object.values(operations)){
    for(const response of Object.values(operation.responses||{}))if(response.schema?.type==='file')response.schema={type:'string',format:'binary'};
  }
  return {...(v2?{swagger:'2.0',host:base.host,basePath:'/',schemes:[base.protocol.slice(0,-1)],produces:['application/json']}:
    {openapi:'3.0.3',servers:[{url:origin}]}),info:{title:'AMR Evidence Library',version:'1.0.0',
    description:'Public slide-level source discovery, evidence checks and generated public briefings. Choose an operation by its description.'},paths};
}
function mcpSwagger(origin){
  const url=new URL(origin);
  return {swagger:'2.0',info:{title:'AMR Evidence MCP',version:'1.0.0',description:'Public, read-only AMR source discovery and briefing tools.'},
    host:url.host,basePath:'/',schemes:[url.protocol.slice(0,-1)],paths:{'/api/mcp':{post:{summary:'AMR Evidence MCP server',
    'x-ms-agentic-protocol':'mcp-streamable-1.0',operationId:'InvokeMCP',responses:{'200':{description:'Success'},'202':{description:'Notification accepted.'}}}}}};
}
function json(body,status=200,headers={}){return new Response(JSON.stringify(body),{status,headers:{
  'content-type':'application/json; charset=utf-8','x-content-type-options':'nosniff',...headers}});}
function rpcError(id,code,message,status=200,detail){return json({jsonrpc:'2.0',id:id??null,error:{code,message,...(detail?{data:detail}:{})}},status);}
const handshake=['2025-11-25','2025-06-18','2025-03-26'],versions=['2026-07-28',...handshake];
const serverInfo={name:'amr-evidence-library',title:'AMR Evidence Library',version:'1.0.0'};
const instructions='Use searchPages (scope=evidence) to find checked notes. Use getSourcePage and verifyEvidence before attributing a finding. Mention the publisher and original page; a metadata-only hit is a locator. Use trusted page IDs for deck creation.';
async function readJson(req){
  const length=Number(req.headers.get('content-length'));
  if(length>32768)throw new ApiProblem(413,'The request exceeds 32 KiB.');
  const reader=req.body?.getReader();if(!reader)throw new ApiProblem(400,'A JSON body is required.');
  const parts=[];let bytes=0;
  try{while(true){const next=await reader.read();if(next.done)break;bytes+=next.value.byteLength;
    if(bytes>32768){await reader.cancel();throw new ApiProblem(413,'The request exceeds 32 KiB.');}parts.push(next.value);}}
  finally{reader.releaseLock();}
  const full=new Uint8Array(bytes);let offset=0;for(const part of parts){full.set(part,offset);offset+=part.length;}
  try{return JSON.parse(new TextDecoder().decode(full));}catch{throw new ApiProblem(400,'Expected valid JSON.');}
}
async function mcp(req,url,getLibrary,deck,corpus) {
  if(req.method!=='POST')return new Response(null,{status:405,headers:{Allow:'POST, OPTIONS'}});
  const browserOrigin=req.headers.get('origin');
  if(browserOrigin){
    let allowed=false;try{const o=new URL(browserOrigin);allowed=browserOrigin===url.origin ||
      o.protocol==='https:' && ['copilotstudio.microsoft.com','make.powerapps.com','make.powerautomate.com','mcpinspector.com'].includes(o.hostname);}catch{}
    if(!allowed)return rpcError(null,-32600,'Unrecognized browser origin.',403);
  }
  if(!req.headers.get('content-type')?.toLowerCase().startsWith('application/json'))return rpcError(null,-32600,'Send application/json.',415);
  let msg;try{msg=await readJson(req);}catch(e){return rpcError(null,-32700,e.message,e.status||400);}
  if(!msg||typeof msg!=='object'||Array.isArray(msg)||msg.jsonrpc!=='2.0'||typeof msg.method!=='string')
    return rpcError(null,-32600,'Invalid JSON-RPC request.',400);
  const hasId=Object.hasOwn(msg,'id'),id=msg.id;
  if(hasId&&typeof id!=='string'&&!Number.isSafeInteger(id))return rpcError(null,-32600,'Invalid request ID.',400);
  const params=msg.params??{},meta=params._meta??{};
  if(typeof params!=='object'||Array.isArray(params)||!params)return rpcError(id,-32602,'Expected an object for params.');
  const protocol=req.headers.get('mcp-protocol-version')||meta['io.modelcontextprotocol/protocolVersion'];
  if(protocol&&!versions.includes(protocol)&&msg.method!=='initialize')
    return rpcError(id,-32022,'Unsupported MCP version.',400,{supported:versions});
  if(!hasId)return new Response(null,{status:202});
  const modern=protocol==='2026-07-28'||msg.method==='server/discover';
  const ok=result=>json({jsonrpc:'2.0',id,result:modern?{resultType:'complete',...result}:result});
  if(msg.method==='server/discover')return ok({supportedVersions:versions,capabilities:{tools:{}},instructions,
    _meta:{'io.modelcontextprotocol/serverInfo':serverInfo},ttlMs:300000,cacheScope:'public'});
  if(msg.method==='initialize')return ok({protocolVersion:handshake.includes(params.protocolVersion)?params.protocolVersion:handshake[0],
    capabilities:{tools:{listChanged:false}},serverInfo,instructions});
  if(msg.method==='ping')return ok({});
  const specs=mcpSpecs(deck);
  if(msg.method==='tools/list'){
    if(params.cursor)return rpcError(id,-32602,'No additional tools cursor is available.');
    return ok({tools:specs});
  }
  if(msg.method!=='tools/call')return rpcError(id,-32601,'Method not found.');
  const spec=specs.find(t=>t.name===params.name);if(!spec)return rpcError(id,-32602,'Unknown tool.');
  const args=params.arguments??{};
  if(typeof args!=='object'||!args||Array.isArray(args))return rpcError(id,-32602,'Tool arguments must be an object.');
  try{
    for(const key of spec.inputSchema.required||[])if(!(key in args))throw new ApiProblem(400,'Missing argument '+key+'.');
    if(spec.inputSchema.additionalProperties===false&&Object.keys(args).some(k=>!(k in spec.inputSchema.properties)))throw new ApiProblem(400,'Unexpected tool argument.');
    const data=deck.deckTools.some(t=>t.name===spec.name)?await deck.callDeckTool(spec.name,args,url.origin,corpus):getLibrary().run(spec.name,args,url.origin);
    if(data?.contentBase64 && data.fileUri && data.mimeType){
      const {contentBase64,...info}=data;
      return ok({content:[{type:'text',text:JSON.stringify(info)},{type:'resource',resource:{uri:data.fileUri,mimeType:data.mimeType,blob:contentBase64}}],
        ...(protocol==='2025-03-26'?{}:{structuredContent:info}),isError:false});
    }
    return ok({content:[{type:'text',text:JSON.stringify(data)}],...(protocol==='2025-03-26'?{}:{structuredContent:data}),isError:false});
  }catch(e){return ok({content:[{type:'text',text:e.message||'Tool execution failed.'}],isError:true});}
}
export {json, readTools, mcpSpecs, openApi,mcpSwagger,mcp};
