import { spawn } from 'node:child_process';
import { pathToFileURL } from 'node:url';
import { publicOrigin, startGateway } from './leadership-gateway.mjs';

export function isPublicGateway(env) {
  const expected = new URL(publicOrigin).host;
  const byHost = env.RENDER_EXTERNAL_HOSTNAME === expected;
  const byUrl = env.RENDER_EXTERNAL_URL === publicOrigin;
  if ((byHost || byUrl) && ((env.RENDER_EXTERNAL_HOSTNAME && !byHost) || (env.RENDER_EXTERNAL_URL && !byUrl))) {
    throw new Error('Public Render service identity is inconsistent.');
  }
  return byHost || byUrl;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const gateway = isPublicGateway(process.env);
  if (process.argv[2] === 'prepare') {
    if (!gateway) await import('./scripts/prepare-template.mjs');
  } else if (gateway) {
    await startGateway();
  } else {
    // Keep the existing Node build and server in separate processes to release build memory.
    for (const script of ['build.mjs', 'server.mjs']) {
      const child = spawn(process.execPath, [script], { cwd: new URL('.', import.meta.url), stdio: 'inherit' });
      const stop = () => child.kill('SIGTERM');
      process.once('SIGTERM', stop);
      process.once('SIGINT', stop);
      const code = await new Promise((resolve, reject) => {
        child.once('error', reject);
        child.once('exit', (status) => resolve(status ?? 1));
      });
      process.off('SIGTERM', stop);
      process.off('SIGINT', stop);
      if (code) { process.exitCode = code; break; }
    }
  }
}
