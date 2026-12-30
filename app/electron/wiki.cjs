// Only read the song's basic information block. Recommendations and awards can
// contain exactly the same keywords and must never serve as song evidence.
function wikiFields(body, info = false) {
  const blocks = body?.data?.blocks
  if (!Array.isArray(blocks)) throw Error('音乐百科暂不可用')
  const result = { genres: [] }
  function accept(title, values) {
    const labels = values.filter(v => typeof v === 'string' && v.trim() && v.length <= 100)
      .map(v => v.trim()).filter(v => !['暂无', '未知', '暂无信息', '暂无数据', '-'].includes(v))
    if (title === '语种' && labels.length) result.language = labels[0]
    if (title === '曲风') result.genres = labels.slice(0, 8)
    if (title === '情绪' && labels.length) result.mood = labels.slice(0, 8)
  }
  for (const block of blocks) {
    if (info) {
      for (const part of block.rnData?.blocks ?? []) {
        for (const item of part.blockInfo?.wikiSubElementVos ?? []) {
          accept(item.title, [item.content, ...(item.wikiSubMetaVos ?? []).map(v => v.text)])
        }
      }
    } else if (block.showType === 'SONG_PLAY_ABOUT_TAB_SONG_BASIC') {
      for (const item of block.creatives ?? []) {
        accept(item.uiElement?.mainTitle?.title, [...(item.uiElement?.textLinks ?? []).map(v => v.text),
          ...(item.resources ?? []).map(v => v.uiElement?.mainTitle?.title)])
      }
    }
  }
  return result
}
module.exports = { wikiFields }
