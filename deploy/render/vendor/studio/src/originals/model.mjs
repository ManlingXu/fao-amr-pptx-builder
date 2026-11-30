const RESPONSES='https://api.openai.com/v1/responses';
const messages={
  api_connection:'The connection to OpenAI was interrupted. Your draft is saved. Send the same request again.',
  api_rate_limit:'OpenAI is temporarily limiting requests. Wait a moment, then send the same request again.',
  api_quota:'The OpenAI project has reached its API quota. The demo owner can check project usage and billing.',
  api_throttled:'OpenAI declined this request under a rate or quota limit. The demo owner can check the project limits.',
  api_access:'OpenAI rejected this project’s access to the configured model. The demo owner can check the model and API credentials.',
  api_unavailable:'OpenAI returned a temporary service error. Your draft is saved. Send the same request again.',
  api_rejected:'OpenAI did not accept the model request. The demo owner can check the project and model configuration.',
  output_limit:'GPT reached the response length limit. Try fewer slides at once, then expand the draft.',
  incomplete_output:'GPT did not finish its response. Your draft is saved. Send the request again.',
  invalid_output:'GPT returned a response that could not be used. Your draft is saved. Send the request again.',
  declined:'GPT declined this request. Try rephrasing the brief.',
  configuration:'The demo owner needs to check the configured model name.'
};
class ModelError extends Error {
  constructor(status,reason){super(messages[reason]);this.status=status;this.reason=reason;}
}
export function publicFailure(error){
  return error instanceof ModelError?failureDescription(error.reason):null;
}
export function failureDescription(reason){
  return typeof reason==='string' && Object.hasOwn(messages,reason)?{reason,message:messages[reason]}:null;
}
const clip=(v,n)=>typeof v==='string'?v.trim().slice(0,n):'';
async function remote(fetcher,options) {
  let res;
  try{res=await fetcher(RESPONSES,{...options,redirect:'manual',signal:AbortSignal.timeout(65000)});}
  catch{throw new ModelError(503,'api_connection');}
  if(res.status===429){
    const code=(await res.json().catch(()=>null))?.error?.code;
    const reason=code==='insufficient_quota'?'api_quota':code==='rate_limit_exceeded'?'api_rate_limit':'api_throttled';
    throw new ModelError(429,reason);
  }
  if(res.status===401 || res.status===403)throw new ModelError(502,'api_access');
  if(!res.ok)throw new ModelError(502,res.status>=500?'api_unavailable':'api_rejected');
  try{return await res.json();}catch{throw new ModelError(502,'invalid_output');}
}
export async function model(fetcher,env,schemaName,schema,instructions,payload,tokens,onCompletion,image) {
  const modelName=env.OPENAI_MODEL||env.PPT_STUDIO_OPENAI_MODEL||'gpt-6.2-sol';
  if(!/^[a-zA-Z0-9][a-zA-Z0-9._:-]{0,100}$/.test(modelName))throw new ModelError(503,'configuration');
  const result=await remote(fetcher,{method:'POST',headers:{Authorization:'Bearer '+env.OPENAI_API_KEY,'Content-Type':'application/json'},
    body:JSON.stringify({model:modelName,store:false,instructions,input:image?[{role:'user',content:[{type:'input_text',text:JSON.stringify(payload)},{type:'input_image',detail:'high',image_url:image}]}]:JSON.stringify(payload),
      max_output_tokens:tokens,text:{format:{type:'json_schema',name:schemaName,strict:true,schema}}})});
  const parts=(result.output||[]).flatMap(v=>v.type==='message'&&Array.isArray(v.content)?v.content:[]);
  if(parts.some(p=>p.type==='refusal'))throw new ModelError(422,'declined');
  if(result.status==='incomplete'||result.status==='failed'||result.error)throw new ModelError(502,result.incomplete_details?.reason==='max_output_tokens'?'output_limit':'incomplete_output');
  const content=parts.filter(p=>p.type==='output_text').map(p=>p.text).join('');
  try{const data=JSON.parse(content);if(!data||typeof data!=='object'||Array.isArray(data))throw 0;onCompletion(clip(result.model,100)||modelName,result.usage||{});return data;}
  catch{throw new ModelError(502,'invalid_output');}
}
