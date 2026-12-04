const assert = require('node:assert/strict');
const path = require('node:path');

async function selectedSlide(page) {
  return page.locator('dialog.deck-review[data-ready-page]').evaluate(dialog => {
    const bounds = node => {
      const {x,y,width,height} = node.getBoundingClientRect();
      return {x,y,width,height};
    };
    const visible = [...dialog.querySelectorAll('.review-page')].filter(el => el.getClientRects().length);
    if (visible.length !== 1) throw Error(`Expected one selected slide, found ${visible.length}`);
    const slide = visible[0], image = slide.querySelector('.native-preview-page, .review-paper');
    const active = [...dialog.querySelectorAll('.review-jump')].findIndex(b => b.getAttribute('aria-current') === 'page')+1;
    return {
      active, label:slide.getAttribute('aria-label'), version:dialog.dataset.readyVersion,
      source:image.getAttribute('src'), download:dialog.querySelector('.review-download').getAttribute('href'),
      width:image.naturalWidth || image.viewBox.baseVal.width,
      height:image.naturalHeight || image.viewBox.baseVal.height,
      image:bounds(image), canvas:bounds(slide.querySelector('.review-canvas')),
      controls:bounds(dialog.querySelector('.review-controls')), viewport:{width:innerWidth,height:innerHeight},
    };
  });
}

function assertFitted(result, position) {
  const {image,canvas,controls,viewport,width,height,active,label} = result;
  assert.equal(active,position);
  assert.ok(label.startsWith(`Slide ${position} of `),label);
  assert.ok(width>0 && height>0 && image.width>0 && image.height>0);
  const scale = Math.min(canvas.width/width,canvas.height/height);
  assert.ok(Math.abs(image.width-width*scale)<1 && Math.abs(image.height-height*scale)<1,
    `Incorrect fit for ${width}×${height} slide in ${canvas.width}×${canvas.height} canvas`);
  assert.ok(image.x>=canvas.x-1 && image.y>=canvas.y-1 &&
    image.x+image.width<=canvas.x+canvas.width+1 && image.y+image.height<=canvas.y+canvas.height+1);
  assert.ok(image.x>=-1 && image.y>=-1 && image.x+image.width<=viewport.width+1);
  assert.ok(image.y+image.height<=controls.y+1 && controls.y+controls.height<=viewport.height+1);
}

// Run on a loaded dialog so browser resizes, navigation and both drawers use
// the same state and the same downloaded/rendered export throughout.
async function checkPreviewViewports(page, directory, label, position=2) {
  const original=page.viewportSize(), results=[];
  const jump=page.locator('.review-jump').nth(position-1);
  await jump.click();
  for (const [name,width,height] of [
    ['desktop',1440,900],['short-laptop',1366,550],['tablet',800,1024],
    ['mobile',390,844],['mobile-landscape',844,390]
  ]) {
    await page.setViewportSize({width,height});
    const measured=await selectedSlide(page);
    assertFitted(measured,position);
    results.push({name,...measured});
    await page.screenshot({path:path.join(directory,`${label}-${name}.png`),animations:'disabled'});
  }
  await jump.focus();
  await page.keyboard.press('ArrowLeft');
  assertFitted(await selectedSlide(page),position-1);
  await page.keyboard.press('PageDown');
  assertFitted(await selectedSlide(page),position);
  const source=page.getByRole('button',{name:/^Source · slide/});
  if (await source.count()) {
    await source.click();
    assertFitted(await selectedSlide(page),position);
    await page.getByRole('button',{name:'Back to preview'}).click();
  }
  const design=page.getByRole('button',{name:'Change template',exact:true});
  if (await design.isEnabled()) {
    await design.click();
    await page.locator('.review-drawer select').selectOption('custom');
    assertFitted(await selectedSlide(page),position);
    await page.getByRole('button',{name:'Back',exact:true}).click();
  }
  await page.setViewportSize(original);
  return results;
}

module.exports={assertFitted,checkPreviewViewports,selectedSlide};
