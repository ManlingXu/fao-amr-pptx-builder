import notes from './evidence/notes.json' with {type:'json'};
import discoveryIndex from './evidence/discovery.json' with {type:'json'};
import {createDiscovery} from './evidence/discovery.mjs';
import {createLibrary, countryAliases, briefingPages} from './evidence/knowledge.mjs';
import {wholeReport} from './evidence/brief-request.mjs';
import {callDeckTool} from './evidence/deck.mjs';

// Pinned to the published AMR Presentation Library. Keep the publisher's original
// page numbers and note translations even if the live service is unreachable.
const origin = typeof __APPROVED_LIBRARY_ORIGIN__ === 'string'
  ? __APPROVED_LIBRARY_ORIGIN__ : 'https://amr-evidence-library.light-sun-3036.chatgpt.site';
const sources = new Map(notes.sources.filter(source => source.status === 'verified').map(source => [source.id, source]));
const checked = new Map(notes.pages.filter(page => page.titleKind === 'editorial-summary' &&
  /^E\d{3,6}$/.test(page.evidenceId)).map(page => [page.evidenceId, page]));
const library = createLibrary(notes);
export const snapshotDate = notes.verifiedAt;

export function assessChecked(input) {
  return library.run('assessEvidenceCoverage', input, origin);
}

export function briefingPool(subject){
  const report=wholeReport(subject,notes.sources);
  return {wholeReport:!!report,ids:briefingPages(subject,notes,library,origin,report)};
}

function publicURL(value) {
  try {
    const url = new URL(value);
    return url.protocol === 'https:' && !url.username && !url.password ? url.href : null;
  } catch { return null; }
}

// Only local checked records can supply display text, speaker notes and file links.
// A search hit, a client-supplied slide, or a model completion can supply an ID.
export function checkedPage(id, language = 'en') {
  const page = checked.get(id), source = page && sources.get(page.sourceId);
  if (!source || !Number.isInteger(page.page) || page.page < 1 || page.page > source.slideCount) return null;
  const publisherUrl = publicURL(source.url), sourceUrl = publicURL(source.downloadUrl);
  if (!publisherUrl || !sourceUrl) return null;
  const edition = language === 'en' ? page : language === 'zh'
    ? {title:page.titleZh, summary:page.summaryZh} : notes.translations?.[id]?.[language];
  if (!edition || typeof edition.title !== 'string' || !edition.title.trim() ||
      typeof edition.summary !== 'string' || !edition.summary.trim()) return null;
  return {evidenceId:id, sourceId:source.id, page:page.page, title:edition.title, summary:edition.summary,
    notes:edition.summary, sourceTitle:source.title, publisher:source.publisher, issued:source.issued,
    sourceUrl, originalDownloadUrl:sourceUrl, publisherUrl,
    citationUrl:new URL('/sources/'+encodeURIComponent(source.id)+'/#slide-'+page.page,origin).href,
    archiveMember:source.archiveMember || null, downloadKind:source.downloadKind || 'presentation',
    sourceSha256:source.expectedSha256 || null, slideXmlSha256:page.slideXmlSha256 || null,
    originalPart:page.originalPart || null,
    language, adapted:false};
}

const fold = value => String(value).normalize('NFKD').replace(/\p{M}/gu,'').toLowerCase();
const canon = value => fold(value).replace(/(?:ies|ied)$/,'y').replace(/(?:ing|ed|es|s)$/,'');
const segmenter = new Intl.Segmenter('zh', {granularity:'word'});
function words(text) {return [...segmenter.segment(fold(text))].filter(token=>token.isWordLike).map(token=>token.segment);}
const queryGlue = new Set(words(`a an the s is are be was were has had have do did does us what which who how when where can could would should i we me my this that these those they their them you your please show tell describe explain find give list create make write prepare build edit revise add include cover outline deck presentation briefing slide slides powerpoint ppt pptx about of on into in for with by between from or and to as at only evidence source sources checked original public using use used according relevant reports report reported examples topic page pages count brief concise current research give discuss draft
qui que quoi comment quel quels quelle quelles est sont ce ces dans sur au aux par pour du de des le la les une un et en selon montrez rédigez préparer créez faire expliquez présentation diapositives diapositiva diapositif
que cual cuales como donde se ha un una unos unas de del a al el los las y para por en con sobre su sus cual cuales muestre mostrar crea crear explicar explique presentacion diapositivas
ما ماذا كيف هل من الى في على عن هذه هذا التي الذي بين لدى وهل يرجى اعرض انشئ انشاء اعداد شرائح عرض تقديمي
的 了 吗 呢 是 有 如何 怎么 怎样 哪 哪些 什么 请 根据 按照 原始 公开 资料 幻灯片 做 制作 生成 简报 演示 文稿 介绍 总结 展示 给 关于 向 与 及 和 在 通过 针对 他们 该 问题 张 页 份 用 使用`));
const wordCache=new Map();
function vocabulary(id) {
  if(wordCache.has(id))return wordCache.get(id);
  const p=checked.get(id), s=p&&sources.get(p.sourceId);
  if(!s)return [];
  const countries=Object.values(countryAliases).map(group=>[...group]).filter(group=>group.some(alias=>fold(alias)===fold(s.country)));
  const text=[p.title,p.summary,p.titleZh,p.summaryZh,...p.tags,s.title,s.country,s.topic,...countries.flat(),
    ...Object.values(notes.translations[id]||{}).flatMap(o=>[o.title,o.summary])].join(' ');
  const terms=words(text);
  if(p.tags.some(label=>/outreach/i.test(label)) &&
      /\b(?:radio|broadcasts?|meetings?|farm visits?|training)\b/i.test(p.summary)) {
    terms.push(...words('channels communication methods ways communicating'));
  }
  wordCache.set(id,terms);
  return terms;
}

// A common word such as "radio" must not turn "radio astronomy" into an AMR
// hit. Every remaining substantive term must occur in the candidate selection.
export function coversQuestion(question,ids) {
  const wanted=words(question).filter(word=>!queryGlue.has(word));
  if(!wanted.length)return false;
  const terms=new Set(ids.flatMap(vocabulary));
  const normal=new Set([...terms].map(canon));
  return wanted.every(word=>terms.has(word) || normal.has(canon(word)));
}

const discovery = createDiscovery(discoveryIndex);
function locator(row) {
  return {...row, citationUrl:new URL(row.citationPath,origin).href};
}
export function suggestOriginalPages(question,{explicit=false}={}) {
  if(!question || question.length>600) return [];
  const rows=discovery.search(question,{limit:12});
  // A geography alone does not make an unrelated factual question about that
  // country's slides. Discovery-only requests may expressly name a collection.
  return rows.filter(row => row.matchedTopics.length || (explicit && (fold(row.sourceTitle).includes(fold(question)) ||
    row.sourceId===question || Object.values(countryAliases).some(aliases=>[...aliases].some(a=>fold(a)===fold(question)))))).slice(0,3).map(locator);
}

export async function evidenceFallback(urlString, init = {}) {
  const url = new URL(urlString);
  const method = (init.method || 'GET').toUpperCase();
  if (url.origin !== origin) return new Response(null, {status:404});
  try {
    if (method === 'GET' && url.pathname === '/api/v1/assess') {
      return Response.json(assessChecked(Object.fromEntries(url.searchParams)));
    }
    if (method === 'POST' && url.pathname === '/api/v1/decks/build') {
      const args = JSON.parse(init.body);
      return Response.json(callDeckTool('buildPublicDeck', args, origin, notes));
    }
    return new Response(null, {status:404});
  } catch (error) {
    return Response.json({error:'Could not match the request with the archived public notes.'}, {status:error.status || 400});
  }
}
