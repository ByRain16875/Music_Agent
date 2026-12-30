// Public metadata only. No app account, playback, lyrics or AI requests.
const api = require('@neteasecloudmusicapienhanced/api')
const { wikiFields } = require('../electron/wiki.cjs')
const ids = process.argv.slice(2)
if (!ids.length || ids.length > 20 || !ids.every(id => /^[1-9]\d{0,19}$/.test(id))) throw Error('请输入 1 至 20 个编号')
async function probe() {
  const {body} = await api.song_detail({ids: ids.join(','), timeout: 8000})
  for (const song of body.songs) {
    console.log(song.id, song.name, song.originCoverType, Boolean(song.mark & 131072), song.pop)
    for (const action of ['song_wiki_summary', 'song_wiki_info', 'album']) {
      const start = Date.now()
      try {
        const {body} = await api[action]({id: action === 'album' ? song.al.id : song.id, timeout: 8000})
        const data = action === 'album' ? {language: body.album?.language, genre: body.album?.genre,
          tags: body.album?.tags} : wikiFields(body, action === 'song_wiki_info')
        console.log(action, body.code, Date.now() - start, JSON.stringify(data))
      } catch (e) {
        console.log(action, e?.body?.code ?? e?.status ?? 'error', Date.now() - start)
      }
    }
  }
}
probe().catch(() => { console.error('歌曲详情请求失败'); process.exitCode = 1 })
