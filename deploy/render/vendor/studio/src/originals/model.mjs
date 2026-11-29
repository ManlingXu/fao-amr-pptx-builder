const RESPONSES='https://api.openai.com/v1/responses';
function problem(status,message){const error=new Error(message);error.status=status;return error;}
const clip=(v,n)=>typeof v==='string'?v.trim().slice(0,n):'';
async function remote(fetcher,url,options,costly=false){
  let res;
  try{res=await fetcher(url,{...options,redirect:'manual',signal:AbortSignal.timeout(costly?65000:18000)});}
  catch{throw problem(503,costly?'The GPT service did not complete this request.':'The public evidence service could not be reached.');}
  if(!res.ok) {
    const status=res.status===429?429:costly?502:503;
    throw problem(status,costly?(res.status===429?'OpenAI declined this request because of an API quota or rate limit.':
      res.status===401||res.status===403?'OpenAI rejected the server’s project credentials or model access.':'The GPT service could not complete the request.'):
      'The public library could not validate the selected evidence or file.');
  }
  try{return await res.json();}catch{throw problem(502,costly?'The GPT service returned an unreadable response.':'The evidence service returned an unreadable response.');}
}
export async function model(fetcher,env,schemaName,schema,instructions,payload,tokens,onCompletion,image) {
  const modelName=env.OPENAI_MODEL||env.PPT_STUDIO_OPENAI_MODEL||'gpt-6.2-sol';
  if(!/^[a-zA-Z0-9][a-zA-Z0-9._:-]{0,100}$/.test(modelName))throw problem(503,'A valid server-side OpenAI model is required.');
  const result=await remote(fetcher,RESPONSES,{method:'POST',headers:{Authorization:'Bearer '+env.OPENAI_API_KEY,'Content-Type':'application/json'},
    body:JSON.stringify({model:modelName,store:false,instructions,input:image?[{role:'user',content:[{type:'input_text',text:JSON.stringify(payload)},{type:'input_image',detail:'high',image_url:image}]}]:JSON.stringify(payload),
      max_output_tokens:tokens,text:{format:{type:'json_schema',name:schemaName,strict:true,schema}}})},true);
  const parts=(result.output||[]).flatMap(v=>v.type==='message'&&Array.isArray(v.content)?v.content:[]);
  if(parts.some(p=>p.type==='refusal'))throw problem(422,'GPT declined this request. Please rephrase the brief.');
  if(result.status==='incomplete'||result.status==='failed'||result.error)throw problem(502,'GPT did not return a complete response. Try a shorter brief.');
  const content=parts.filter(p=>p.type==='output_text').map(p=>p.text).join('');
  try{const data=JSON.parse(content);if(!data||typeof data!=='object'||Array.isArray(data))throw 0;onCompletion(clip(result.model,100)||modelName,result.usage||{});return data;}
  catch{throw problem(502,'GPT returned an invalid structured result.');}
}
