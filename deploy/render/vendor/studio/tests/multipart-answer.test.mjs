import assert from 'node:assert/strict';
import test from 'node:test';
import {answerText} from '../src/originals/agent.mjs';

test('a comparison in chat retains the group names that explain which finding is which',()=>{
  const rows=[{title:'Antibiotics',summary:'Treatment was most often reported.'},
    {title:'Dewormers',summary:'Disease prevention was most often reported.'}];
  assert.equal(answerText(rows),'Antibiotics — Treatment was most often reported.\n\nDewormers — Disease prevention was most often reported.');
  assert.equal(answerText([rows[0]]),rows[0].summary);
  assert.equal(answerText([{title:'Antibiotics',summary:'Antibiotics were discussed first.'},rows[1]]).split('\n')[0],
    'Antibiotics were discussed first.');
});
