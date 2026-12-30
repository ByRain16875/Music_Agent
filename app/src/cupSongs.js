// One artist per draw. Only remove recognizable recording credits and version
// suffixes, since parentheses can be an integral part of a song's title.
const recording = /现场|演唱会|音乐会|巡演|不插电|原声|重制|重录|重唱|重新录制|录音室|伴奏|纯音乐|混音|翻唱|清唱|主题曲|片尾曲|插曲|片头曲/u
const edition = /(?:合唱|独唱|钢琴|吉他|加速|慢速|降调|升调|特别|专辑|单曲|完整|原唱?|新|纪念|修复|抒情|电影|剧场|试听|dj|\d{4})版|(?:国|粤|英|日|韩|普通|闽南|华)(?:语|文|话)版?/iu
const credit = /\b(?:live|acoustic|remix|mix|remaster(?:ed)?|instrumental|demo|version|ver|edit|unplugged|karaoke|re-recorded|mono|stereo|cover|feat|ft|featuring|sped up|slowed|deluxe|bonus track|full length)\b/iu
/** @param {string} label */
const version = label => recording.test(label) || edition.test(label) || credit.test(label)
const bare = /(?:^|\s)(?:live|remix|demo|acoustic|instrumental|unplugged|(?:\d{4}\s+)?remaster(?:ed)?(?:\s+\d{4})?|(?:feat|ft)\.?\s+.+)$/iu
const chinese = /(?:现场版|演唱会版|伴奏版|国语版|粤语版|重制版|重录版|混音版|纯音乐版|不插电版|完整版|钢琴版|合唱版|独唱版|翻唱版|live版|dj版)$/iu

/** @param {string} title */
export function cupTitle(title) {
  let name = title.normalize('NFKC').toLowerCase().trim()
  for (;;) {
    // Peel one trailing annotation at a time, preserving meaningful subtitles.
    const group = name.match(/[([【「《]([^()[\]【】「」《》]+)[)\]】」》]\s*$/u)
    const dash = name.match(/\s*[-–—~:]\s*([^-–—~:]+)$/u)
    const annotation = group && version(group[1]) ? group :
      dash && version(dash[1]) ? dash : name.match(bare) ?? name.match(chinese)
    if (!annotation) break
    const base = name.slice(0, annotation.index).trim()
    if (!base) break
    name = base
  }
  return name.replace(/妳/g, '你').replace(/[\s\p{P}\u200b-\u200d\ufeff]/gu, '') || name
}

/**
 * @template {{external_id: string, title: string}} T
 * @param {T[]} songs
 */
export function cupEntries(songs) {
  const ids = new Set()
  const names = new Set()
  return songs.filter(song => {
    const title = cupTitle(song.title)
    if (ids.has(song.external_id) || names.has(title)) return false
    ids.add(song.external_id)
    names.add(title)
    return true
  })
}
