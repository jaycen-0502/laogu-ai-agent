type LooseProxy = Record<string, unknown>

const PUBLIC_KEY_ALIASES = ['public-key', 'publicKey', 'public_key', 'pbk'] as const
const SHORT_ID_ALIASES = ['short-id', 'shortId', 'short_id', 'sid'] as const

function isRecord(value: unknown): value is LooseProxy {
  return !!value && typeof value === 'object' && !Array.isArray(value)
}

function firstText(record: LooseProxy, keys: readonly string[]): string {
  for (const key of keys) {
    const value = record[key]
    if (value === undefined || value === null) continue
    const text = String(value).trim()
    if (text) return text
  }
  return ''
}

function deleteAliases(record: LooseProxy, keys: readonly string[]) {
  for (const key of keys) {
    delete record[key]
  }
}

export function normalizeVlessRealityImport<T extends LooseProxy>(proxy: T): T {
  if (String(proxy.type || '').trim().toLowerCase() !== 'vless') {
    return proxy
  }

  const hasKebabOptions = Object.prototype.hasOwnProperty.call(proxy, 'reality-opts')
  const hasCamelOptions = Object.prototype.hasOwnProperty.call(proxy, 'realityOpts')
  if (!hasKebabOptions && !hasCamelOptions) {
    return proxy
  }

  const rawOptions = hasKebabOptions ? proxy['reality-opts'] : proxy.realityOpts
  const options: LooseProxy = isRecord(rawOptions) ? { ...rawOptions } : {}
  const publicKey = firstText(options, PUBLIC_KEY_ALIASES) || firstText(proxy, PUBLIC_KEY_ALIASES)
  const shortID = firstText(options, SHORT_ID_ALIASES) || firstText(proxy, SHORT_ID_ALIASES)

  if (!publicKey) {
    const name = String(proxy.name || '').trim() || '未命名节点'
    throw new Error(`节点「${name}」缺少 REALITY 公钥，请将 public-key 和 short-id 缩进到 reality-opts 下`)
  }

  deleteAliases(options, PUBLIC_KEY_ALIASES)
  deleteAliases(options, SHORT_ID_ALIASES)
  options['public-key'] = publicKey
  if (shortID) options['short-id'] = shortID

  const normalized: LooseProxy = { ...proxy, 'reality-opts': options }
  delete normalized.realityOpts
  deleteAliases(normalized, PUBLIC_KEY_ALIASES)
  deleteAliases(normalized, SHORT_ID_ALIASES)
  return normalized as T
}
