export function internalPath(value) {
  if (typeof value !== 'string' || !value.startsWith('/') || value.startsWith('//') || value.includes('\\')) return '/'
  const path = value.split(/[?#]/, 1)[0]
  return /^\/login\/?$/i.test(path) ? '/' : value
}
