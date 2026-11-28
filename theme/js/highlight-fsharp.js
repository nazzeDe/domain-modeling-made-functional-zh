/*
 * highlight.js 10.1.1 的 "common" 精简构建不含 fsharp（csharp/sql 在），
 * 所以 F# 代码块一直是纯文本。这里离线 vendor 官方语法文件补注册，
 * 不引 CDN，站点可离线/内网使用。
 * 语法文件来源：highlightjs/cdn-release@10.1.1 build/languages/fsharp.min.js
 * 注册后自己再跑一次 highlightAll：book.js 的首次高亮可能早于本文件执行。
 */
hljs.registerLanguage("fsharp",function(){"use strict";return function(e){var n={begin:"<",end:">",contains:[e.inherit(e.TITLE_MODE,{begin:/'[a-zA-Z0-9_]+/})]};return{name:"F#",aliases:["fs"],keywords:"abstract and as assert base begin class default delegate do done downcast downto elif else end exception extern false finally for fun function global if in inherit inline interface internal lazy let match member module mutable namespace new null of open or override private public rec return sig static struct then to true try type upcast use val void when while with yield",illegal:/\/\*/,contains:[{className:"keyword",begin:/\b(yield|return|let|do)!/},{className:"string",begin:'@"',end:'"',contains:[{begin:'""'}]},{className:"string",begin:'"""',end:'"""'},e.COMMENT("\\(\\*","\\*\\)"),{className:"class",beginKeywords:"type",end:"\\(|=|$",excludeEnd:!0,contains:[e.UNDERSCORE_TITLE_MODE,n]},{className:"meta",begin:"\\[<",end:">\\]",relevance:10},{className:"symbol",begin:"\\B('[A-Za-z])\\b",contains:[e.BACKSLASH_ESCAPE]},e.C_LINE_COMMENT_MODE,e.inherit(e.QUOTE_STRING_MODE,{illegal:null}),e.C_NUMBER_MODE]}}}());

// mdBook 的 highlight.js 构建只导出 highlightBlock（没有 highlightAll），而且
// book.js 的首次高亮早于本文件执行，F# 代码块会停在 no-highlight，所以注册后
// 把自己负责的代码块重新高亮一遍。
document.addEventListener("DOMContentLoaded", function () {
    if (!window.hljs || typeof hljs.highlightBlock !== "function") return;
    var blocks = document.querySelectorAll("pre code.language-fsharp");
    Array.prototype.forEach.call(blocks, function (el) {
        hljs.highlightBlock(el);
    });
});
