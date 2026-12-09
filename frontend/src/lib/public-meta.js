// Meta-only slice of the blog/solutions content: titles, descriptions and
// footer kickers. Fihrist.jsx (every public route, including the landing)
// needs only this to set <title>/meta and render the footer; importing the
// full content modules there shipped all 10 blog article bodies (~336KB
// source) in the landing chunk. The full bodies load with the lazy
// Blog/Solutions chunks. public-meta.test.js pins this file to the source
// content so the two cannot drift.
export const BLOG_INDEX = {
  "title": {
    "ar": "مدونة FIHRIST: أدلة عملية لأصحاب المتاجر",
    "en": "FIHRIST Blog: Practical Guides for Store Owners"
  },
  "description": {
    "ar": "أدلة عملية لأصحاب المتاجر: البيع على واتساب، متابعة المخزون، الرد على العملاء، والمتابعة، وقراءة تقارير المبيعات.",
    "en": "Practical guides for store owners: selling on WhatsApp, tracking inventory, replying to customers, following up, and reading sales reports."
  },
  "h1": {
    "ar": "أدلة عملية لتبيع بشكل أكثر انتظامًا.",
    "en": "Practical guides to sell in a more organized way."
  },
  "lede": {
    "ar": "مقالات قصيرة بخطوات تطبّقها اليوم، مكتوبة لأصحاب المتاجر الذين يبيعون عبر المحادثات.",
    "en": "Short articles with steps you can apply today, written for store owners who sell through conversations."
  }
};
export const BLOG_META = {
  "how-to-sell-on-whatsapp-organized": {
    "title": {
      "ar": "كيف تبيع على واتساب بشكل منظم | FIHRIST",
      "en": "How to Sell on WhatsApp in an Organized Way | FIHRIST"
    },
    "description": {
      "ar": "دليل عملي لتنظيم البيع على واتساب: قالب لاستلام الطلب، ردود جاهزة، مسؤول وحالة لكل محادثة، ومتابعة بموعد.",
      "en": "A practical guide to organizing WhatsApp sales: an order template, ready replies, an owner and status per chat, and dated follow-ups."
    }
  },
  "inventory-tracking-for-small-stores": {
    "title": {
      "ar": "كيف تتابع المخزون في متجر صغير | FIHRIST",
      "en": "How to Track Inventory in a Small Store | FIHRIST"
    },
    "description": {
      "ar": "طريقة بسيطة لمتابعة المخزون في متجر صغير: تعريف الوحدة، تسجيل الحركة، الحد الأدنى، والجرد، مع مثال عملي وأخطاء شائعة.",
      "en": "A simple way to track inventory in a small store: defining the unit, recording movement, minimum levels, and counting, with a worked example."
    }
  },
  "crm-vs-order-log-difference": {
    "title": {
      "ar": "الفرق بين CRM وسجل الطلبات للمتاجر | FIHRIST",
      "en": "CRM vs Order Log: The Difference for Stores | FIHRIST"
    },
    "description": {
      "ar": "ما الفرق بين نظام CRM وسجل الطلبات؟ متى يكفيك أحدهما، ومتى تحتاج الاثنين مرتبطين لتبيع أكثر لنفس العملاء.",
      "en": "What is the difference between a CRM and an order log? When one is enough, and when you need both linked to sell more to the same customers."
    }
  },
  "reply-to-customers-faster-unified-inbox": {
    "title": {
      "ar": "كيف ترد على العملاء أسرع بصندوق موحد | FIHRIST",
      "en": "Reply to Customers Faster with a Unified Inbox | FIHRIST"
    },
    "description": {
      "ar": "كيف يقلل الصندوق الموحد زمن الرد على العملاء عبر واتساب وماسنجر وإنستجرام وتيليجرام، وما الذي تنظمه قبل أن تبدأ.",
      "en": "How a unified inbox cuts reply time across WhatsApp, Messenger, Instagram, and Telegram, and what to organize before you start."
    }
  },
  "follow-up-customers-who-went-quiet": {
    "title": {
      "ar": "كيف تتابع العملاء الذين توقفوا عن الرد | FIHRIST",
      "en": "How to Follow Up With Customers Who Went Quiet | FIHRIST"
    },
    "description": {
      "ar": "دليل عملي للمتابعة: متى ترسل، وماذا تقول في كل موقف، وجدول مواعيد، وقوالب رسائل، ومتى تتوقف دون إزعاج.",
      "en": "A practical follow-up guide: when to send, what to say in each situation, a timing table, message templates, and when to stop."
    }
  },
  "prevent-overselling-and-stockouts": {
    "title": {
      "ar": "كيف تتجنب بيع منتج نفد من المخزون | FIHRIST",
      "en": "How to Avoid Selling Items That Are Out of Stock | FIHRIST"
    },
    "description": {
      "ar": "لماذا تبيع منتجًا غير متوفر؟ أسباب وحلول: رقم واحد لكل خيار، الحجز عند الاتفاق، حدود إعادة الطلب، وقوالب اعتذار.",
      "en": "Why do stores sell items they no longer have? Causes and fixes: one number per option, reserving at agreement, reorder points, and apology templates."
    }
  },
  "whatsapp-order-taking-checklist": {
    "title": {
      "ar": "قائمة تحقق لاستلام الطلبات على واتساب | FIHRIST",
      "en": "A Checklist for Taking Orders on WhatsApp | FIHRIST"
    },
    "description": {
      "ar": "قائمة تحقق تفصيلية لاستلام الطلب على واتساب: ما تؤكده، وما تسجله، ورسالة تأكيد جاهزة، وحلول التعديل والإلغاء والنفاد.",
      "en": "A detailed WhatsApp order checklist: what to confirm, what to record, a ready confirmation message, and fixes for changes, cancellations, and stockouts."
    }
  },
  "ai-assistant-for-store-customer-replies": {
    "title": {
      "ar": "هل يناسب متجرك مساعد ذكاء اصطناعي للردود؟ | FIHRIST",
      "en": "Is an AI Assistant Right for Your Store Replies? | FIHRIST"
    },
    "description": {
      "ar": "دليل تشغيل مساعد ذكاء اصطناعي في متجرك: خطة أربعة أسابيع، أسئلة آمنة وأخرى خطرة، طريقة مراجعة الإجابات، وخطوات عند الخطأ.",
      "en": "A rollout guide for an AI assistant in your store: a four week plan, safe versus risky questions, how to audit answers, and what to do when it is wrong."
    }
  },
  "pos-for-small-shops-what-to-look-for": {
    "title": {
      "ar": "كيف تختار نظام كاشير لمحل صغير | FIHRIST",
      "en": "How to Choose a POS System for a Small Shop | FIHRIST"
    },
    "description": {
      "ar": "دليل شراء لنظام كاشير في محل صغير: قائمة تقييم، خطة تجربة أسبوع، أسئلة للبائع، علامات حمراء، وروتين إقفال اليوم.",
      "en": "A buying guide for a small shop POS: an evaluation checklist, a one week trial plan, vendor questions, red flags, and a daily closing routine."
    }
  },
  "sales-report-basics-for-store-owners": {
    "title": {
      "ar": "أساسيات قراءة تقرير المبيعات لصاحب المتجر | FIHRIST",
      "en": "Sales Report Basics for Store Owners | FIHRIST"
    },
    "description": {
      "ar": "كيف تقرأ تقرير مبيعاتك: المقاييس الأساسية بصيغ حسابها، روتين أسبوعي، مثال بأرقام افتراضية، وفخاخ المقارنة.",
      "en": "How to read your sales report: the basic metrics with their formulas, a weekly routine, a worked example with hypothetical numbers, and comparison traps."
    }
  }
};
export const SOLUTIONS_INDEX = {
  "title": {
    "ar": "حلول FIHRIST لإدارة المبيعات والمحادثات",
    "en": "FIHRIST Solutions for Sales and Conversations"
  },
  "description": {
    "ar": "استعرض حلول FIHRIST: نظام مبيعات واتساب، إدارة مخزون، مساعد مبيعات بالذكاء الاصطناعي، صندوق محادثات موحد، وكاشير.",
    "en": "Explore FIHRIST solutions: WhatsApp sales system, inventory management, AI sales assistant, unified inbox, and POS cashier."
  },
  "h1": {
    "ar": "حلول لكل خطوة في دورة البيع.",
    "en": "Solutions for every step of the sales cycle."
  },
  "lede": {
    "ar": "اختر الجزء الذي يهمك الآن: المحادثات، المخزون، الكاشير، أو المساعد الذكي. كلها تعمل على نفس بيانات العميل والطلب.",
    "en": "Start with the part that matters to you now: conversations, inventory, the cashier, or the AI assistant. All of them share the same customer and order data."
  }
};
export const SOLUTIONS_META = {
  "whatsapp-sales-system": {
    "title": {
      "ar": "نظام مبيعات واتساب للمتاجر | FIHRIST",
      "en": "WhatsApp Sales System for Stores | FIHRIST"
    },
    "description": {
      "ar": "حوّل محادثات واتساب إلى مبيعات منظمة: اربط كل رسالة بالعميل والمنتج والطلب، وتابع الخطوة التالية من مكان واحد.",
      "en": "Turn WhatsApp conversations into organized sales: link every message to the customer, product, and order, and follow the next step in one place."
    },
    "kicker": {
      "ar": "نظام مبيعات واتساب",
      "en": "WhatsApp sales system"
    }
  },
  "inventory-management-system": {
    "title": {
      "ar": "نظام إدارة مخزون مربوط بالمبيعات | FIHRIST",
      "en": "Inventory Management Linked to Sales | FIHRIST"
    },
    "description": {
      "ar": "اعرف ما بيع وما بقي: يربط FIHRIST المخزون بالطلبات والمبيعات، ويعرّف الصنف برمز QR لتسجيل البيع بدقة.",
      "en": "See what sold and what is left: FIHRIST links inventory to orders and sales, and identifies items with a QR code for accurate sale records."
    },
    "kicker": {
      "ar": "إدارة المخزون",
      "en": "Inventory management"
    }
  },
  "ai-sales-assistant": {
    "title": {
      "ar": "مساعد مبيعات بالذكاء الاصطناعي | FIHRIST",
      "en": "AI Sales Assistant for Stores | FIHRIST"
    },
    "description": {
      "ar": "مساعد عملاء يجيب اعتمادًا على بيانات متجرك، ومساعد تحليل يشرح أداء المبيعات. فريقك يراجع ويتدخل وقتما أراد.",
      "en": "A customer assistant that answers from your store data and an analysis assistant that explains sales performance. Your team can review and step in anytime."
    },
    "kicker": {
      "ar": "المساعد الذكي",
      "en": "AI assistant"
    }
  },
  "unified-inbox": {
    "title": {
      "ar": "صندوق محادثات موحد للعملاء | FIHRIST",
      "en": "Unified Customer Inbox for Stores | FIHRIST"
    },
    "description": {
      "ar": "اجمع واتساب وماسنجر وإنستجرام وتيليجرام وشات الموقع في صندوق واحد مع سجل العميل، ومسؤول واضح لكل محادثة.",
      "en": "Bring WhatsApp, Messenger, Instagram, Telegram, and web chat into one inbox with the customer record and a clear owner for each conversation."
    },
    "kicker": {
      "ar": "صندوق موحد",
      "en": "Unified inbox"
    }
  },
  "pos-cashier-system": {
    "title": {
      "ar": "نظام كاشير POS مربوط بالمخزون | FIHRIST",
      "en": "POS Cashier System Linked to Stock | FIHRIST"
    },
    "description": {
      "ar": "كاشير يسجل البيع ويخصم المخزون ويربط الطلب بالعميل. استخدم نفس بيانات المنتجات في المحادثات والمبيعات.",
      "en": "A cashier that records the sale, updates stock, and links the order to the customer. Use the same product data in conversations and sales."
    },
    "kicker": {
      "ar": "الكاشير",
      "en": "POS cashier"
    }
  },
  "sales-crm-for-stores": {
    "title": {
      "ar": "إدارة علاقات العملاء (CRM) للمتاجر | FIHRIST",
      "en": "Sales CRM for Stores and Shops | FIHRIST"
    },
    "description": {
      "ar": "سجل عميل واحد يجمع محادثاته وطلباته ومنتجاته وخطوته التالية، بدل جداول متفرقة وملاحظات ضائعة.",
      "en": "One customer record that gathers conversations, orders, products, and the next step, instead of scattered sheets and lost notes."
    },
    "kicker": {
      "ar": "إدارة علاقات العملاء للمتاجر",
      "en": "Sales CRM for stores"
    }
  },
  "order-management-system": {
    "title": {
      "ar": "نظام إدارة الطلبات للمتاجر | FIHRIST",
      "en": "Order Management System for Stores | FIHRIST"
    },
    "description": {
      "ar": "سجّل الطلب من المحادثة، واربطه بالعميل والمنتج والمخزون، وتابع ما تم وما يحتاج متابعة.",
      "en": "Record the order from the conversation, link it to the customer, product, and stock, and track what is done and what needs follow-up."
    },
    "kicker": {
      "ar": "إدارة الطلبات",
      "en": "Order management"
    }
  }
};
