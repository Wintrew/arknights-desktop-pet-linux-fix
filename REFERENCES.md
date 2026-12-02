# 参考文献与动作来源

## 音乐情绪识别

两套数据都用两个连续数值描述听感。**唤醒度**（arousal）表示从平静到激动，**效价**（valence）表示从负面到正面。例如，紧张的乐句可以同时具有高唤醒度和低效价。

**PMEmo**　Kejun Zhang, Hui Zhang, Simeng Li, Changyuan Yang, Lingyun Sun (2018). *The PMEmo Dataset for Music Emotion Recognition*. Proceedings of the 2018 ACM International Conference on Multimedia Retrieval (ICMR ’18), pp. 135–142. [DOI 10.1145/3206025.3206037](https://doi.org/10.1145/3206025.3206037) · [作者数据仓库](https://github.com/HuiZhangDB/PMEmo)

作者人工截取 794 首流行歌曲的副歌，请 457 名参与者标注听感，并同步记录皮肤电活动。数据包含整个片段的评分，以及每半秒一次的动态评分。作者用 openSMILE 提取声音特征，再分别回归两个评分。公开实验中，静态任务用每段 6,373 维特征，动态任务用每个时间段 260 维特征，支持向量回归是其中一种基线。[静态实验](https://github.com/HuiZhangDB/PMEmo/blob/master/static_MER.ipynb) · [动态实验](https://github.com/HuiZhangDB/PMEmo/blob/master/dynamic_MER.ipynb)

**DEAM**　Anna Aljanaki, Yi-Hsuan Yang, Mohammad Soleymani (2017). *Developing a benchmark for emotional analysis of music*. PLOS ONE, 12(3), e0173392. [DOI 10.1371/journal.pone.0173392](https://doi.org/10.1371/journal.pone.0173392) · [日内瓦大学数据页](https://cvml.unige.ch/databases/DEAM/)

DEAM 汇集 1,802 首歌曲或片段，保留整体评分，也提供随时间变化的唤醒度和效价标注。论文比较了 MediaEval 各团队预测情绪曲线的方法，用相关系数评价起伏是否同步，用均方根误差衡量分值偏差。作者报告，结合丰富声学特征的循环神经网络，尤其是 LSTM，在动态识别任务中表现较好。[DEAM 论文全文](https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0173392)

**桌宠如何使用数据**　我们从 PMEmo 2019 版选取 200 段副歌，署名主艺人互不重复。100 段用于校准本地运行的岭回归，另外 100 段用于验收。输入取自音频，包括高频占比、高频能量的持续程度，以及相隔一拍的低音相似度。另用 DEAM 的 48 段做独立验收，以听众的片段整体评分为参照。两组验收对唤醒度高低分别判对 78/100 和 29/48。这些结果衡量片段整体强弱，逐秒情绪、副歌边界和具体舞步的合适程度仍需分别评估。[桌宠的实时实现](music.py)

## 舞步参考

**侧点轻礼**　美国芭蕾舞剧院的 *battement tendu* 词条描述了活动脚沿地面伸出、脚尖保持触地再收回的过程。澳大利亚芭蕾舞团的 *port de bras* 和 *demi-plié* 词条分别示范手臂换位与浅屈膝。桌宠取其中的侧点、弧形展臂和轻屈膝，按角色的腿长和手臂活动范围编排成一次小礼。[美国芭蕾舞剧院术语词典](https://www.abt.org/explore/learn/ballet-dictionary/) · [澳大利亚芭蕾舞团动作词汇](https://australianballet.com.au/ballet-101/ballet-vocabulary)

**花瓣托颊**　日系手势参考 FRUITS ZIPPER《わたしの一番かわいいところ》的官方排练。编舞者槙田紗子在采访中谈到脸颊旁比心，也讲了如何让一侧肩膀随节拍轻动，对应一句副歌。桌宠用八拍完成这组手势。一只手托在下颊旁，另一只手留在胸前，头向托颊的手微倾，重心随拍轻移，乐句末把手放下。[FRUITS ZIPPER 官方排练视频](https://www.youtube.com/watch?v=jVtD6Hg844w) · [编舞者访谈](https://popnroll.tv/articles/32265)
