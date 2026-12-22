// 轻量 fetch 封装：所有页面通过统一函数调用 REST API，错误信息取后端 detail。

export class ApiError extends Error {
  constructor(message, status, code) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
  }
}

function buildUrl(path, params) {
  const url = new URL(path, window.location.origin);
  if (params) {
    for (const [key, value] of Object.entries(params)) {
      if (value !== null && value !== undefined && value !== '') {
        url.searchParams.set(key, String(value));
      }
    }
  }
  return url;
}

async function request(method, path, options = {}) {
  const { params = null, body = undefined } = options;
  const url = buildUrl(path, params);
  const init = { method, headers: { Accept: 'application/json' } };
  if (body !== undefined) {
    init.headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(url, init);
  } catch (err) {
    throw new ApiError('网络请求失败，请检查后端服务是否已启动', 0, 'network_error');
  }
  let data = null;
  const text = await response.text();
  if (text) {
    try {
      data = JSON.parse(text);
    } catch (err) {
      data = null;
    }
  }
  if (!response.ok) {
    const detail = data && typeof data.detail === 'string' ? data.detail : `请求失败（HTTP ${response.status}）`;
    throw new ApiError(detail, response.status, data && data.code ? data.code : 'http_error');
  }
  return data;
}

export const api = {
  get: (path, params = null) => request('GET', path, { params }),
  post: (path, body = {}) => request('POST', path, { body }),
  put: (path, body = {}) => request('PUT', path, { body }),
  delete: (path) => request('DELETE', path),
};

export function assetPath(relative) {
  return `/assets/${relative}`;
}
