# 领域建模：函数式方法（中译）

Scott Wlaschin《Domain Modeling Made Functional》的中文翻译，用 [mdBook](https://rust-lang.github.io/mdBook/) 发布的静态站点。

译文由 AI 模型 **gpt-sol6.2** 生成。

在线阅读：<https://nazzede.github.io/domain-modeling-made-functional-zh/>

## 构建

需要 mdBook v0.5.4：

```bash
mdbook build                    # 输出到 book/
python3 scripts/check_book.py   # 验收自查：章节 / SUMMARY / 图片 / 链接 / 脚注 / 残留页码 / 删除线
```

本地预览：`mdbook serve --open`。

## 参与

翻译问题直接改 `src/*.md` —— `src/ch*.md` 是按章节拆好的普通 Markdown，改一个词就行，不需要任何工具链。提 PR 后 CI 会自动构建并发布。

**不要提交 `book/`**：它是构建产物，已在 `.gitignore` 里。

`src/` 由 `scripts/split_mdbook.py` 从 PDF 抽取结果拆分生成，该脚本依赖仓库外的原始抽取文件，因此只能修改 `src/` 后重建，不能重跑拆章管线。

## 版权

原文《Domain Modeling Made Functional》版权归 Scott Wlaschin 与 The Pragmatic Bookshelf 所有。本仓库是非官方、非商业的中文翻译，仅供学习交流，不得用于商业用途；如版权方有异议，请联系删除。
