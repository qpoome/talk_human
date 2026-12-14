import { locale } from '../core/i18n';
import us from '@shared/locales/en-US/demo.json';
import type { PresetScenario } from '../types';

const chinesePresets: PresetScenario[] = [
  {
    id: 'workplace-midnight-boss',
    title: '主管半夜施壓甩鍋',
    badge: '職場去噪',
    modeHint: 'workplace',
    history: [
      {
        speaker: 'me',
        text: '主管您好，Q3 提案簡報初版已經放到共用資料夾，下午 5 點有先寄信同步進度。',
      },
      {
        speaker: 'other',
        text: '剛才客戶臨時又改了方向，我以為你應該會自己先抓到這個風險。',
      },
    ],
    latestMessage:
      '這案子老闆非常看重喔！你再想想這樣交出去合不合適，明天早上 9 點開會前我不想看到任何意外，辛苦了：）',
    demoRouterReason: '對話包含主管、客戶改需求、簡報交付與隔日開會期限，明確屬於職場情境。',
    demoBriefing: {
      detected_mode: 'workplace',
      truth: '主管希望明早 9 點開會前確認提案，但還沒說明客戶改了哪些要求。',
      core_intent:
        '「老闆很看重」可能讓人有壓力。先問清楚新方向，再談時程，現在還無法判斷誰該負責。',
      action_items: [
        '先要到「客戶修改後的具體要求」，避免半夜盲改做白工。',
        '用書面確認今晚能調整的範圍與交付時間，留存紀錄。',
        '若需求不明確，把確認優先順序的決策球禮貌丟回給主管。',
      ],
      radar: [
        { label: '情緒雜訊值', score: 82, level: 'high', note: '微笑表情配威脅式語氣' },
        { label: '甩鍋指數', score: 91, level: 'high', note: '事前未同步卻暗示你該預知' },
        { label: '真實急迫度', score: 68, level: 'medium', note: '明早 9 點有會，但缺規格' },
      ],
      suggested_replies: [
        {
          style: '專業對齊版',
          text: '收到！為了確保明天 9 點版本完全對齊客戶新方向，方便麻煩您同步一下客戶剛才調整的 2～3 個重點嗎？我拿到後馬上整理並更新到簡報中。',
        },
        {
          style: '佛系保命版',
          text: '了解，我也希望明天開會順利。因為剛才還沒看到客戶最新的修改內容，您方便先轉寄或簡單列點給我嗎？我這邊優先處理。',
        },
        {
          style: '溫和設界線版',
          text: '明白這案子很重要。目前我手邊只有下午 5 點前的需求版本，若客戶方向有大改，麻煩您先確認要保留與更動哪幾頁，今晚我可以先把核心頁更新完成，細節明天會上再對齊。',
        },
      ],
    },
  },
  {
    id: 'workplace-passive-colleague',
    title: '同事溫柔推工作',
    badge: '職場去噪',
    modeHint: 'workplace',
    history: [
      {
        speaker: 'other',
        text: '嗨嗨，上次那個報表格式你做得超好看的！',
      },
      {
        speaker: 'me',
        text: '謝謝～那份模板我有放在 Notion，可以直接複製來用喔。',
      },
    ],
    latestMessage:
      '我有看了一下但好像有點複雜哈哈，你對這塊比較熟應該 10 分鐘就搞定了吧？反正我們是同一個專案的，這次就拜託大神順手幫我拉一下數據囉🙏',
    demoRouterReason: '涉及專案報表、同事協作與工作量轉移，屬於典型職場邊界溝通。',
    demoBriefing: {
      detected_mode: 'workplace',
      truth: '同事覺得報表操作複雜，希望你幫忙拉數據。',
      core_intent:
        '「10 分鐘」只是對方的估計，可能低估了工時。你可以先確認需要幫到哪一步。',
      action_items: [
        '不要被「10 分鐘搞定」帶節奏，避免建立以後都找你代做的先例。',
        '若真的要協助，只提供「卡關排除」或明確告知自己手邊排程已滿。',
      ],
      radar: [
        { label: '職場憤怒值', score: 15, level: 'low', note: '表面客氣友善，無正面衝突' },
        { label: '甩鍋指數', score: 88, level: 'high', note: '戴高帽＋低估他人時間成本' },
        { label: '真實急迫度', score: 35, level: 'low', note: '未提明確截止時間' },
      ],
      suggested_replies: [
        {
          style: '溫和設界線版',
          text: '哈哈沒那麼神啦，這份拉數據加上校對其實大概需要一小時，我這兩天手邊的交付比較滿。你先照 Notion 步驟拉一版，卡在哪一步截圖給我，我抽空幫你看！',
        },
        {
          style: '專業對齊版',
          text: '我目前正在趕這週的進度，可能沒辦法直接代拉喔。如果你這邊真的來不及，看要不要先跟 PM 同步調整一下彼此的優先順序？',
        },
        {
          style: '佛系保命版',
          text: '感謝稱讚～不過我今天排程已經滿到下班了，可能幫不上忙耶。模板裡我有寫公式註解，直接套數字應該就 OK 囉！',
        },
      ],
    },
  },
  {
    id: 'dating-soft-ball',
    title: '曖昧對象偷偷丟球',
    badge: '感情互動',
    modeHint: 'dating',
    history: [
      {
        speaker: 'other',
        text: '今天下班雨超大，差點在捷運站變落湯雞 🌧️',
      },
      {
        speaker: 'me',
        text: '辛苦了！那你有平安回到家嗎？',
      },
    ],
    latestMessage:
      '到家了啦～話說我剛剛滑到一家超酷的深夜拉麵店，就在你公司附近欸，但我身邊朋友這週末好像都沒空，好可惜喔只能先收藏了😮‍💨',
    demoRouterReason: '主動分享日常並暗示週末空檔與使用者公司附近的餐廳，明顯屬於曖昧互動。',
    demoBriefing: {
      detected_mode: 'dating',
      truth: '對方分享了一間你公司附近的拉麵店，也提到朋友這週末沒空。',
      core_intent:
        '地點和時間可能是在暗示邀約，也可能只是分享新發現。',
      action_items: [
        '有興趣的話，可以先問對方想不想一起去。',
        '直接給出具體時間選項（例如週五晚或週六晚），把邀約落地。',
      ],
      radar: [
        { label: '曖昧丟球率', score: 94, level: 'high', note: '地點＋時間＋空檔三要素齊全' },
        { label: '好感訊號強度', score: 86, level: 'high', note: '主動延續話題並釋放邀請空間' },
        { label: '反話／試探指數', score: 42, level: 'medium', note: '用「好可惜」測試你會不會主動' },
      ],
      suggested_replies: [
        {
          style: '幽默接球版',
          text: '身為地頭蛇，怎麼能讓它只停在收藏夾裡？這週五晚上或週六晚上，讓我榮幸擔任你的拉麵飯友吧 🍜',
        },
        {
          style: '直球升溫版',
          text: '那別先收藏了，我這週末剛好有空，直接一起去踩點吧！你週六晚上方便嗎？',
        },
        {
          style: '穩重留白版',
          text: '那家我好像也聽過！聽起來很適合下雨天去吃一碗，這週末如果你不介意的話，我可以陪你去試試看～',
        },
      ],
    },
  },
  {
    id: 'dating-reverse-psychology',
    title: '反話與安全感試探',
    badge: '感情互動',
    modeHint: 'dating',
    history: [
      {
        speaker: 'me',
        text: '抱歉剛剛臨時加班開會，現在才看到訊息！',
      },
      {
        speaker: 'other',
        text: '喔喔沒關係啊，工作比較重要嘛。',
      },
    ],
    latestMessage:
      '你最近應該都很忙吧，其實週末也不用勉強約沒關係，你好好休息就好，真的不用管我啦。',
    demoRouterReason: '伴隨晚回訊息後的退讓與反話語氣，屬於情感安全感試探情境。',
    demoBriefing: {
      detected_mode: 'dating',
      truth: '對方說週末不必勉強見面，希望你休息。',
      core_intent:
        '可能是體貼，也可能希望有些空間。這句話不足以判斷對方是否失望。',
      action_items: [
        '先謝謝對方體諒，避免直接認定是反話。',
        '若還沒確認行程，留給對方選擇的空間。',
      ],
      radar: [
        { label: '反話／試探指數', score: 89, level: 'high', note: '連用三次「不用／沒關係」為典型退讓訊號' },
        { label: '曖昧丟球率', score: 65, level: 'medium', note: '期待你主動給出安全感與確認' },
        { label: '好感訊號強度', score: 78, level: 'high', note: '會在意你有沒有空代表有投入感情' },
      ],
      suggested_replies: [
        {
          style: '直球升溫版',
          text: '謝謝你體諒。週末不勉強，我也希望你能好好休息。',
        },
        {
          style: '幽默接球版',
          text: '收到，這週先讓行事曆也休個假～',
        },
        {
          style: '穩重留白版',
          text: '剛才忙到沒先說一聲是我的疏忽，讓你覺得打擾我了很不好意思。週末完全不勉強，我是真的想跟你出來走走，我們照原本約的時間見好嗎？',
        },
      ],
    },
  },
];

function example(id: string, title: string, mode: string, history: string, latestMessage: string,
  reason: string, cue: string): PresetScenario {
  const reading = us.cases.find(c => c.id === cue)!;
  return {
    id, title, badge: mode, modeHint: mode,
    history: [{ speaker: 'me', text: history }], latestMessage,
    demoRouterReason: reason,
    demoBriefing: {
      detected_mode: mode, truth: reading.truth, core_intent: reading.intent,
      action_items: ['Check the details before deciding what to do.'],
      radar: [
        { label: 'Room for interpretation', score: 60, level: 'medium', note: 'Demo estimate' },
        { label: 'Evidence of urgency', score: 20, level: 'low' },
      ],
      suggested_replies: [
        {style: 'Clarify', text: reading.reply},
        {style: 'Buy time', text: 'Let me think about that and get back to you.'},
      ],
    },
  };
}

const englishPresets = [
  example('email', 'Per my last email', 'workplace', 'Which deck are we using for the client meeting?',
    'Per my last email, can you confirm which slides are final?',
    'The follow-up concerns a client presentation.', 'followup'),
  example('favor', 'The five-minute favor', 'workplace', 'I have a few minutes before my next meeting.',
    'Quick favor. Could you take a look at all 87 slides? Should take five minutes.',
    'A coworker is asking for help with a presentation.', 'favor'),
  example('tacos', 'Is this a date?', 'dating', 'I keep hearing about that taco truck.',
    'I’m going on Friday. Wanna come?', 'A one-on-one invitation can be ambiguous.', 'invite'),
  example('fine', 'The period in “fine.”', 'friends', 'Sorry I bailed on trivia night.',
    'It’s fine.', 'This follows a canceled plan with a friend.', 'fine'),
];

export function getPresets() {
  return locale === 'en-US' ? englishPresets : chinesePresets;
}
