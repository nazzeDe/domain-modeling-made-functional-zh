#!/usr/bin/env python3
"""把 book_source_temp/output.md 拆成 mdBook 的 src/ 树。

可重复运行：每次都会覆盖 src/*.md、src/images/、src/SUMMARY.md。
源文件只读，脚本不写 book_source_temp/ 下的任何东西。

用法：python3 scripts/split_mdbook.py
"""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
SOURCE_DIR = PROJECT.parent / "book_source_temp"
SOURCE = SOURCE_DIR / "output.md"
IMAGES = SOURCE_DIR / "images"
# 手工补的插图：PDF 里是纯矢量，pymupdf4llm 没导出。book_source_temp 只读、
# src/images 每次重建，所以放项目内 assets/，构建时并进 src/images。
ASSETS = PROJECT / "assets" / "images"
SRC = PROJECT / "src"
REPORT = PROJECT / "scripts" / "page_refs.txt"

# 页码引用：, 123 / ，123 / 、123 / 123–125 / xi / xi–xii
PAGE = r"(?:\d+(?:\s*[–—−-]\s*\d+)?|[ivxlcdm]+(?:\s*[–—−-]\s*[ivxlcdm]+)?)"
PAGE_REF = re.compile(rf"(?:[，,、]\s*(?:{PAGE})(?:\s*[、，,]\s*(?:{PAGE}))*)")

FSHARP = re.compile(r"\|>|\b(?:let|type|match|fun|module|namespace|member)\b")
JSON_BLOCK = re.compile(r'^\s*[\[{][\s\S]*"[^"\n]+"\s*:\s*[\s\S]*[\]}]\s*$')
SQL_BLOCK = re.compile(r"^\s*(?:select|insert|update|delete|create\s+table)\b", re.I | re.M)
SHELL_BLOCK = re.compile(r"^\s*(?:\$ |dotnet |curl |npm |pip )", re.M)
PY_BLOCK = re.compile(r"^\s*(?:def \w+\(|import \w+|from \w+ import )", re.M)


def label_fence(body: list[str]) -> str:
    """给裸围栏猜一个语言标记，猜不准返回空串（即保持裸围栏）。"""
    text = "\n".join(body)
    head = next((ln for ln in body if ln.strip()), "")
    if head.lstrip().startswith(("{", "[")) and JSON_BLOCK.match(text):
        return "json"
    if SQL_BLOCK.search(text):
        return "sql"
    if SHELL_BLOCK.search(text) and not FSHARP.search(text):
        return "shell"
    if PY_BLOCK.search(text) and not FSHARP.search(text):
        return "python"
    if FSHARP.search(text):
        return "fsharp"
    return ""


def add_fence_langs(lines: list[str]) -> tuple[list[str], dict[str, int]]:
    out: list[str] = []
    stats = {"opened": 0, "labelled": 0, "bare": 0}
    inside = False
    body: list[str] = []
    slot = -1
    for line in lines:
        if line.lstrip().startswith("```"):
            stripped = line.strip()
            if not inside:
                inside, body, slot = True, [], -1
                stats["opened"] += 1
                if stripped == "```":
                    slot = len(out)
                    out.append(stripped)  # 先占位，闭合时按内容决定语言
                else:
                    out.append(line)
                continue
            inside = False
            if slot >= 0:
                lang = label_fence(body)
                out[slot] = "```" + lang if lang else "```"
                stats["labelled" if lang else "bare"] += 1
            out.append(stripped)
            continue
        if inside:
            body.append(line)
        out.append(line)
    return out, stats


# ---------------------------------------------------------------------------
# PDF 跨页会把一个代码清单切成两个围栏块，中间夹一行碎片（例如 `` `else` ``）。
# 这里把「薄夹层」的两块合回一个围栏：中间只隔 1–2 行、且那几行看起来是代码
# 碎片时才算，正文段落/脚注定义/图片行/索引条目一律不碰。
# check_book.py 直接复用 find_thin_split_listings()，两边不写两套判断。
# ---------------------------------------------------------------------------

FENCE_OPEN = re.compile(r"^```(\S*)\s*$")
FRAGMENT_BANNED = ("。", "！", "？", "：")
FRAGMENT_CJK = re.compile(r"[\u4e00-\u9fff]")
LIST_ITEM = re.compile(r"^(?:[-*+]\s|\d+\.\s)")


def _as_code_fragment(line: str) -> str | None:
    """像被切断的代码碎片就返回该放回代码里的文本，否则 None。"""
    s = line.strip()
    if not s or len(s) >= 60:
        return None
    if any(ch in s for ch in FRAGMENT_BANNED):
        return None
    if s.startswith(("#", "![", "[^", ">", "|")) or LIST_ITEM.match(s):
        return None
    if s.count("|") >= 2 and s.startswith("|"):
        return None  # 表格行
    wrapped = re.fullmatch(r"`([^`\n]+)`", s)
    if wrapped:
        return wrapped.group(1)
    if "`" in s or FRAGMENT_CJK.search(s):
        return None  # 中文短句是正文，不是代码
    return s


def _fence_blocks(lines: list[str]) -> list[tuple[int, int, str]]:
    """(开围栏行, 闭围栏行, 语言)，0-based，只认顶层围栏。"""
    blocks: list[tuple[int, int, str]] = []
    i, n = 0, len(lines)
    while i < n:
        if lines[i].lstrip().startswith("```"):
            m = FENCE_OPEN.match(lines[i].strip())
            lang = m.group(1) if m else ""
            j = i + 1
            while j < n and not lines[j].lstrip().startswith("```"):
                j += 1
            if j >= n:
                break
            blocks.append((i, j, lang))
            i = j + 1
        else:
            i += 1
    return blocks


def find_thin_split_listings(lines: list[str]) -> list[dict]:
    """列出被切成两块、只隔 1–2 行代码碎片的清单（0-based 下标）。"""
    blocks = _fence_blocks(lines)
    found: list[dict] = []
    for (a_open, a_close, a_lang), (b_open, b_close, b_lang) in zip(blocks, blocks[1:]):
        gap = lines[a_close + 1 : b_open]
        nonblank = [ln for ln in gap if ln.strip()]
        if not nonblank or len(nonblank) > 2:
            continue
        frags = [_as_code_fragment(ln) for ln in nonblank]
        if any(f is None for f in frags):
            continue
        found.append(
            {
                "a_open": a_open,
                "a_close": a_close,
                "b_open": b_open,
                "b_close": b_close,
                "gap": nonblank,
                "frags": frags,
                "lang": a_lang or b_lang,
            }
        )
    return found


def rejoin_split_listings(
    body: list[str], fname: str, stats: dict[str, int]
) -> list[str]:
    """把被 PDF 分页切开的清单合回一个围栏块；语言取先出现/非空的那个。"""
    lines = list(body)
    # 从左到右一次合一块、合完重新扫描：连续三块（A|B|C）被同一段薄夹层连在
    # 一起时，按原始下标一次性合并会算错位置、吃掉围栏。
    while True:
        hits = find_thin_split_listings(lines)
        if not hits:
            break
        hit = hits[0]
        a_open, a_close = hit["a_open"], hit["a_close"]
        b_open, b_close = hit["b_open"], hit["b_close"]
        merged = (
            lines[:a_close]
            + list(hit["frags"])
            + lines[b_open + 1 : b_close]
            + ["```"]
            + lines[b_close + 1 :]
        )
        if hit["lang"]:
            merged[a_open] = "```" + hit["lang"]
        lines = merged
        stats[fname] = stats.get(fname, 0) + 1
        stats["total"] = stats.get("total", 0) + 1
    return lines


BAR_AT_COL0 = re.compile(r"^\|")
MATCH_WITH = re.compile(r"\bmatch\b.*\bwith\b")


def fix_fsharp_bar_indent(
    body: list[str], fname: str, stats: dict[str, int]
) -> list[str]:
    """fsharp 围栏里顶格的 | 分支，缩到最近一条 match … with 的缩进。"""
    out: list[str] = []
    inside = False
    lang = ""
    match_indent: int | None = None
    for line in body:
        if line.lstrip().startswith("```"):
            inside = not inside
            lang = line.strip()[3:].strip() if inside else ""
            match_indent = None
            out.append(line)
            continue
        if inside and lang.startswith("fsharp"):
            stripped = line.strip()
            if BAR_AT_COL0.match(line) and match_indent is not None:
                out.append(" " * match_indent + line)
                stats[fname] = stats.get(fname, 0) + 1
                stats["total"] = stats.get("total", 0) + 1
                continue
            if stripped and not stripped.startswith("|"):
                if MATCH_WITH.search(stripped):
                    match_indent = len(line) - len(line.lstrip())
                elif not line.startswith((" ", "\t")):
                    match_indent = None
        out.append(line)
    return out


# 有 9 处清单被 PDF 排版拍成了"列表项 + 半截围栏"：代码行被切成加粗关键词、
# 斜体、行内代码，两侧各挂半个围栏。复原文本逐行取自英文原版 PDF 的等宽字体
# 区域（DejaVuSansMono，缩进由 x 偏移 / 4.69pt 推出），不是靠去标记猜的。
# 签名（首行/末行）匹配不到、或命中数不等于本表条数，就退出，绝不静默跳过。
LISTING_RESTORES = [
    dict(
        file="ch04.md",
        first='- **`let`** `printQuantity aOrderQty =` **`match`** `aOrderQty` **`with`**',
        last='- `| KilogramQuantity kgQty -> printfn` _`"%g kg"`_ `kgQty`',
        close_fence=False,
        check='printfn "%g kg" kgQty',
        body="""
```fsharp
let printQuantity aOrderQty =
  match aOrderQty with
  | UnitQuantity uQty ->
    printfn "%i units" uQty
  | KilogramQuantity kgQty ->
    printfn "%g kg" kgQty
```
""",
    ),
    dict(
        file="ch09.md",
        first="- **`let`** `toCustomerInfo (customer:UnvalidatedCustomerInfo) : CustomerInfo =`",
        last="customerInfo",
        close_fence=True,
        check='let emailAddress = customer.EmailAddress |> EmailAddress.create',
        body="""
```fsharp
let toCustomerInfo (customer:UnvalidatedCustomerInfo) : CustomerInfo =
  // create the various CustomerInfo properties
  // and throw exceptions if invalid
  let firstName = customer.FirstName |> String50.create
  let lastName = customer.LastName |> String50.create
  let emailAddress = customer.EmailAddress |> EmailAddress.create
  // create a PersonalName
  let name : PersonalName = {
    FirstName = firstName
    LastName = lastName
    }
  // create a CustomerInfo
  let customerInfo : CustomerInfo = {
    Name = name
    EmailAddress = emailAddress
    }
  // ... and return it
  customerInfo
```
""",
    ),
    dict(
        file="ch09.md",
        first="- **`let`** `toProductCode (checkProductCodeExists:CheckProductCodeExists) productCode =`",
        last="|> checkProduct",
        close_fence=True,
        check='predicateToPassthru errorMsg checkProductCodeExists productCode',
        body="""
```fsharp
let toProductCode (checkProductCodeExists:CheckProductCodeExists) productCode =
  // create a local ProductCode -> ProductCode function
  // suitable for using in a pipeline
  let checkProduct productCode =
    let errorMsg = sprintf "Invalid: %A" productCode
    predicateToPassthru errorMsg checkProductCodeExists productCode
  // assemble the pipeline
  productCode
  |> ProductCode.create
  |> checkProduct
```
""",
    ),
    dict(
        file="ch09.md",
        first="- _`/// Transform a ValidatedOrderLine to a PricedOrderLine`_",
        last="}",
        close_fence=True,
        check='LinePrice = linePrice',
        body="""
```fsharp
/// Transform a ValidatedOrderLine to a PricedOrderLine
let toPricedOrderLine getProductPrice (line:ValidatedOrderLine) : PricedOrderLine =
  let qty = line.Quantity |> OrderQuantity.value
  let price = line.ProductCode |> getProductPrice
  let linePrice = price |> Price.multiply qty
  {
    OrderLineId = line.OrderLineId
    ProductCode = line.ProductCode
    Quantity = line.Quantity
    LinePrice = linePrice
    }
```
""",
    ),
    dict(
        file="ch10.md",
        nth=1,  # 这一行清单在章内出现两次（第一处是 throw 版），取第二处
        first="- **`let`** `validateOrder unvalidatedOrder =`",
        last="// etc",
        close_fence=True,
        # 伪代码（"..." 与 "or return Error" 都是散文式占位），裸围栏，不标 fsharp
        check='| ?: AuthenticationException -> Error "bad credentials"',
        body="""
```
let validateOrder unvalidatedOrder =
  let orderIdResult = ... create order id (or return Error)
  if orderIdResult is Error then
    return
  let customerInfoResult = ... create name (or return Error)
  if customerInfoResult is Error then
    return
  try
    let shippingAddressResult = ... create valid address (or return Error)
    if shippingAddress is Error then
      return
    // ...
  with
  | ?: TimeoutException -> Error "service timed out"
  | ?: AuthenticationException -> Error "bad credentials"
  // etc
```
""",
    ),
    dict(
        file="ch10.md",
        first="- **`let`** `functionAWithFruitError input = input`",
        last="- `|> Result.mapError AppleErrorCase`",
        close_fence=False,
        check='|> Result.mapError AppleErrorCase',
        body="""
```fsharp
let functionAWithFruitError input =
  input
  |> functionA
  |> Result.mapError AppleErrorCase
```
""",
    ),
    dict(
        file="ch10.md",
        first="- _`// type of functionA`_",
        last="// type of functionAWithFruitError Apple -> Result<Bananas,FruitError>",
        close_fence=True,
        check='// type of functionAWithFruitError',
        body="""
```fsharp
// type of functionA
Apple -> Result<Bananas,AppleError>
// type of functionAWithFruitError
Apple -> Result<Bananas,FruitError>
```
""",
    ),
    dict(
        file="ch12.md",
        first="- _`// do first call`_ `markAsFullyPaid connection invoiceId`",
        last="| Ok _ -> ...",
        close_fence=True,
        check='unmarkAsFullyPaid connection invoiceId',
        body="""
```fsharp
// do first call
markAsFullyPaid connection invoiceId
// do second call
let result = markPaymentCompleted connection paymentId
// if second call fails, do compensating transaction
match result with
| Error err ->
  // compensate for error
  unmarkAsFullyPaid connection invoiceId
| Ok _ -> ...
```
""",
    ),
    dict(
        file="ch13.md",
        first='- **`let`** `(|UsLocalState|UsRemoteState|International|) address =` '
              '**`if`** `address.Country =` _`"US"`_ **`then match`** `address.State` **`with`**',
        last="International",
        close_fence=True,
        # 脚注定义行留在原位（mdBook 在页尾渲染定义，位置不影响输出）
        check='| "CA" | "OR" | "AZ" | "NV" ->',
        body="""
[^1]: <https://docs.microsoft.com/en-us/dotnet/fsharp/language-reference/active-patterns>

```fsharp
let (|UsLocalState|UsRemoteState|International|) address =
  if address.Country = "US" then
    match address.State with
    | "CA" | "OR" | "AZ" | "NV" ->
      UsLocalState
    | _ ->
      UsRemoteState
  else
    International
```
""",
    ),
    # ---- 第七轮：剩余 17 个被拍成列表项的清单（同一病因，PDF 印刷页：119/202/218/240/265/267/285）----
    dict(
        file="ch06.md",
        first="`type` `CustomerEmail =`",
        last="- `| Verified` **`of`** `EmailAddress`",
        close_fence=False,
        check="| Verified of EmailAddress",
        body="""
```fsharp
type CustomerEmail =
  | Unverified of EmailAddress
  | Verified of EmailAddress
```
""",
    ),
    dict(
        file="ch06.md",
        # 上一个规则吃掉第一处后，这里自动命中第二处
        first="`type` `CustomerEmail =`",
        last="- `| Verified` **`of`** `VerifiedEmailAddress` "
             "_`// different from normal EmailAddress`_",
        close_fence=False,
        check="VerifiedEmailAddress",
        body="""
```fsharp
type CustomerEmail =
  | Unverified of EmailAddress
  | Verified of VerifiedEmailAddress  // different from normal EmailAddress
```
""",
    ),
    dict(
        file="ch10.md",
        first="- **`let`** `validateOrder unvalidatedOrder =`",
        last="- **`let`** `shippingAddress = ... create` **`and`** "
             "`validate shippingAddress...` _`// etc`_",
        close_fence=False,
        check="(or throw exception)",
        body="""
```fsharp
let validateOrder unvalidatedOrder =
  let orderId = ... create order id (or throw exception)
  let customerInfo = ... create info (or throw exception)
  let shippingAddress = ... create and validate shippingAddress...
  // etc
```
""",
    ),
    dict(
        file="ch10.md",
        first="- **`let`** `placeOrder unvalidatedOrder = result {` **`let`** "
              "`! validatedOrder = validateOrder unvalidatedOrder` **`let`** "
              "`! pricedOrder = priceOrder validatedOrder`",
        last="}",
        close_fence=True,
        check="let! pricedOrder = priceOrder validatedOrder",
        body="""
```fsharp
let placeOrder unvalidatedOrder = result {
  let! validatedOrder = validateOrder unvalidatedOrder
  let! pricedOrder = priceOrder validatedOrder
  ...
  return ...
  }
```
""",
    ),
    dict(
        file="ch11.md",
        # 整份清单被压成一行列表项，替换这一行即可
        single=True,
        first="- **`let`** `nameDtoFromDomain (name:Name) :NameDto =` **`let`** "
              "`first = name.First |> String50.value` **`let`** "
              "`last = name.Last |> String50.value {First=first; Last=last}`",
        close_fence=False,
        check="nameDtoFromDomain (name:Name) :NameDto =",
        body="""
```fsharp
let nameDtoFromDomain (name:Name) :NameDto =
    let first = name.First |> String50.value
    let last = name.Last |> String50.value
    {First=first; Last=last}
```
""",
    ),
    dict(
        file="ch12.md",
        first="- **`let`** `convertSingleDbRecord tableName idValue records toDomain =` "
              "**`match`** `records` **`with`**",
        last="- **`let`** `msg = sprintf` _`\"Multiple records found. Table=%s Id=%A\"`_ "
             "`tableName idValue raise (DatabaseError msg)`",
        close_fence=False,
        check="| [dbRecord] ->",
        body="""
```fsharp
let convertSingleDbRecord tableName idValue records toDomain =
  match records with
  // none found
  | [] ->
    let msg = sprintf "Not found. Table=%s Id=%A" tableName idValue
    Error msg // return a Result
  // exactly one found
  | [dbRecord] ->
    dbRecord
    |> toDomain
    |> Ok // return a Result
  // more than one found?
  | _ ->
    let msg = sprintf "Multiple records found. Table=%s Id=%A" tableName idValue
    raise (DatabaseError msg)
```
""",
    ),
    dict(
        file="ch12.md",
        first="- **`let`** `readOneCustomer (productionConnection:SqlConnection) "
              "(CustomerId customerId) =` **`use`** `cmd =` **`new`** "
              "`ReadOneCustomer(productionConnection)` **`let`** "
              "`tableName =` _`\"Customer\"`_",
        last="convertSingleDbRecord tableName customerId records toDomain",
        close_fence=True,
        check="convertSingleDbRecord tableName customerId records toDomain",
        body="""
```fsharp
let readOneCustomer (productionConnection:SqlConnection) (CustomerId customerId) =
  use cmd = new ReadOneCustomer(productionConnection)
  let tableName = "Customer"
  let records = cmd.Execute(customerId = customerId) |> Seq.toList
  convertSingleDbRecord tableName customerId records toDomain
```
""",
    ),
    dict(
        file="ch12.md",
        first="- **`let`** `readOneContact (productionConnection:SqlConnection) "
              "(ContactId contactId) =` **`use`** `cmd =` **`new`** "
              "`ReadOneContact(productionConnection)` **`let`** "
              "`tableName =` _`\"ContactInfo\"`_",
        last="convertSingleDbRecord tableName contactId records toDomain",
        close_fence=True,
        check="convertSingleDbRecord tableName contactId records toDomain",
        body="""
```fsharp
let readOneContact (productionConnection:SqlConnection) (ContactId contactId) =
  use cmd = new ReadOneContact(productionConnection)
  let tableName = "ContactInfo"
  let records = cmd.Execute(contactId = contactId) |> Seq.toList
  convertSingleDbRecord tableName contactId records toDomain
```
""",
    ),
    dict(
        file="ch13.md",
        first="`type` `PlaceOrderEvent =`",
        last="- `| AcknowledgmentSent` **`of`** `OrderAcknowledgmentSent`",
        close_fence=False,
        check="| AcknowledgmentSent of OrderAcknowledgmentSent",
        body="""
```fsharp
type PlaceOrderEvent =
  | ShippableOrderPlaced of ShippableOrderPlaced
  | BillableOrderPlaced of BillableOrderPlaced
  | AcknowledgmentSent of OrderAcknowledgmentSent
```
""",
    ),
    # 顺手修：这一块在 PDF 里是正常缩进的清单，导出时丢掉了所有缩进、并把
    # `readOneCustomer ... =` 与 `// create the command ...` / `use cmd = ...` 拼成一行。
    # 该块本身已在 ```fsharp 围栏内，所以 body 不带围栏。
    dict(
        file="ch12.md",
        first="type DbReadError =",
        last="raise (DatabaseError msg)",
        close_fence=False,
        check="| MissingRecord of string",
        body="""
type DbReadError =
  | InvalidRecord of string
  | MissingRecord of string

let readOneCustomer (productionConnection:SqlConnection) (CustomerId customerId) =
  // create the command by instantiating the type we defined earlier
  use cmd = new ReadOneCustomer(productionConnection)
  // execute the command
  let records = cmd.Execute(customerId = customerId) |> Seq.toList
  // handle the possible cases
  match records with
  // none found
  | [] ->
    let msg = sprintf "Not found. CustomerId=%A" customerId
    Error (MissingRecord msg) // return a Result
  // exactly one found
  | [dbCustomer] ->
    dbCustomer
    |> toDomain
    |> Result.mapError InvalidRecord
  // more than one found?
  | _ ->
    let msg = sprintf "Multiple records found for CustomerId=%A" customerId
    raise (DatabaseError msg)
""",
    ),
    # 顺手修：同一页（PDF p218）上 priceOrder 的 4 行清单被压成一行，还断成 `let !`。
    dict(
        file="ch10.md",
        single=True,
        first="let priceOrder input = result { let ! pricedOrder = ... return pricedOrder }",
        close_fence=False,
        check="let! pricedOrder = ...",
        body="""
let priceOrder input = result {
  let! pricedOrder = ...
  return pricedOrder
  }
""",
    ),
    # PDF p116：`| Ok uQty ->` 分支的 3 条语句被压成一行。
    dict(
        file="ch06.md",
        single=True,
        first='printfn "Success. Value is %A" uQty let innerValue = UnitQuantity.value uQty printfn "innerValue is %i" innerValue',
        close_fence=False,
        check='printfn "innerValue is %i" innerValue',
        body="""
  printfn "Success. Value is %A" uQty
  let innerValue = UnitQuantity.value uQty
  printfn "innerValue is %i" innerValue
""",
    ),
    # PDF p136：addItem 的分支、注释和表达式被拍平成两三行。
    dict(
        file="ch07.md",
        first="let addItem cart item =",
        last="// ignore cart",
        close_fence=False,
        check="ActiveCart {UnpaidItems = item :: existingItems}",
        body="""
let addItem cart item =
  match cart with
  | EmptyCart ->
    // create a new active cart with one item
    ActiveCart {UnpaidItems=[item]}
  | ActiveCart {UnpaidItems=existingItems} ->
    // create a new ActiveCart with the item added
    ActiveCart {UnpaidItems = item :: existingItems}
  | PaidCart _ ->
    // ignore
    cart
""",
    ),
    # PDF p137：makePayment 的 ActiveCart 分支同样被拍平。
    dict(
        file="ch07.md",
        first="let makePayment cart payment =",
        last="| PaidCart _ -> // ignore cart",
        close_fence=False,
        check="PaidCart {PaidItems = existingItems; Payment=payment}",
        body="""
let makePayment cart payment =
  match cart with
  | EmptyCart ->
    // ignore
    cart
  | ActiveCart {UnpaidItems=existingItems} ->
    // create a new PaidCart with the payment
    PaidCart {PaidItems = existingItems; Payment=payment}
  | PaidCart _ ->
    // ignore
    cart
""",
    ),
    # PDF p144（印刷页 130）：依赖/输入/输出那一串箭头被拍成一行。
    dict(
        file="ch09.md",
        first="type CheckAddressExists =",
        last="CheckProductCodeExists // dependency -> CheckAddressExists // AsyncResult dependency -> UnvalidatedOrder // input -> AsyncResult<ValidatedOrder,ValidationError list > // output",
        close_fence=False,
        check="-> AsyncResult<ValidatedOrder,ValidationError list>  // output",
        body="""
type CheckAddressExists =
  UnvalidatedAddress -> AsyncResult<CheckedAddress,AddressValidationError>
type ValidateOrder =
  CheckProductCodeExists    // dependency
  -> CheckAddressExists     // AsyncResult dependency
  -> UnvalidatedOrder       // input
  -> AsyncResult<ValidatedOrder,ValidationError list>  // output
""",
    ),
    # PDF p195（印刷页 181）：`UnvalidatedAddress -> CheckedAddress` 丢了缩进。
    dict(
        file="ch09.md",
        single=True,
        first="UnvalidatedAddress -> CheckedAddress",
        close_fence=False,
        check="  UnvalidatedAddress -> CheckedAddress",
        body="""
  UnvalidatedAddress -> CheckedAddress
""",
    ),
    # PDF p195（印刷页 181）：去掉 AsyncResult 之后的 ValidateOrder 箭头也压成了一行。
    dict(
        file="ch09.md",
        single=True,
        first="CheckProductCodeExists // dependency -> CheckAddressExists // dependency -> UnvalidatedOrder // input -> ValidatedOrder // output",
        close_fence=False,
        check="-> ValidatedOrder        // output",
        body="""
  CheckProductCodeExists    // dependency
  -> CheckAddressExists     // dependency
  -> UnvalidatedOrder       // input
  -> ValidatedOrder         // output
""",
    ),
    # PDF p189–190（印刷页 175–176）：组合根清单被页面切断，前半段还压成了两行；
    # 中间夹着一条脚注定义（[^1]: suave.io），复原时仍放回围栏之后。
    dict(
        file="ch09.md",
        first="let app : WebPart =",
        last="// set up the routing",
        close_fence=False,
        extend_to_fence=True,
        check=">=> postEvents       // post the events onto queues",
        body="""
```fsharp
let app : WebPart =
  // set up the services used by the workflow
  let checkProductExists = ...
  let checkAddressExists = ...
  let getProductPrice = ...
  let createOrderAcknowledgmentLetter = ...
  let sendOrderAcknowledgment = ...
  let toHttpResponse = ...
  // set up the "placeOrder" workflow
  // by partially applying the services to it
  let placeOrder =
    placeOrder
      checkProductExists
      checkAddressExists
      getProductPrice
      createOrderAcknowledgmentLetter
      sendOrderAcknowledgment
  // set up the other workflows
  let changeOrder = ...
  let cancelOrder = ...
  // set up the routing
  choose
    [ POST >=> choose
      [ path "/placeOrder"
          >=> deserializeOrder // convert JSON to UnvalidatedOrder
          >=> placeOrder       // do the workflow
          >=> postEvents       // post the events onto queues
          >=> toHttpResponse   // return 200/400/etc based on the output
        path "/changeOrder"
          >=> ...
        path "/cancelOrder"
          >=> ...
      ]
    ]
```

[^1]: <https://suave.io/>
""",
    ),
]


def _find_listing_span(lines: list[str], rule: dict) -> tuple[int, int]:
    first = rule["first"]
    hits = [i for i, ln in enumerate(lines) if ln.strip() == first]
    nth = rule.get("nth", 0)
    if len(hits) <= nth:
        raise SystemExit(
            f"[restore] {rule['file']}: 找不到清单起点（第 {nth + 1} 次出现）：{first}"
        )
    start = hits[nth]
    if rule.get("single"):
        return start, start
    end = None
    for j in range(start + 1, len(lines)):
        if lines[j].strip() == rule["last"]:
            end = j
            break
    if end is None:
        raise SystemExit(f"[restore] {rule['file']}: 找不到清单终点：{rule['last']}")
    if rule["close_fence"]:
        k = end + 1
        while k < len(lines) and lines[k].strip() != "```":
            k += 1
        if k >= len(lines):
            raise SystemExit(f"[restore] {rule['file']}: 清单缺少收尾围栏")
        end = k
    if rule.get("extend_to_fence"):
        k = start
        while k >= 0 and not lines[k].strip().startswith("```"):
            k -= 1
        if k < 0:
            raise SystemExit(f"[restore] {rule['file']}: 清单前没有开围栏")
        start = k
        m = end + 1
        while m < len(lines) and not lines[m].strip().startswith("```"):
            m += 1
        if m >= len(lines):
            raise SystemExit(f"[restore] {rule['file']}: 清单后没有收围栏")
        end = m
    return start, end


def restore_flattened_listings(
    body: list[str], fname: str, stats: dict[str, int]
) -> list[str]:
    """把被拍成列表项的清单收回一个围栏块（必须在 convert_footnotes 之后跑）。"""
    rules = [r for r in LISTING_RESTORES if r["file"] == fname]
    if not rules:
        return body
    out = body[:]
    for rule in rules:
        start, end = _find_listing_span(out, rule)
        out[start:end + 1] = rule["body"].strip("\n").split("\n")
        stats[fname] = stats.get(fname, 0) + 1
        stats["total"] = stats.get("total", 0) + 1
    return out


# 正文里 <int>/<T>/<kg> 这类伪泛型会被 Markdown 当成 HTML 内联标签，
# pulldown-cmark 自动补 </int>，原文字符被吞掉（Option<int> 只剩 Option）。
# 只保留书里真正用到的行内标签，其余一律转义；代码围栏、行内代码不动。
INLINE_TAGS = {"sup", "mark"}
TAG_LIKE = re.compile(r"<(/)([A-Za-z][A-Za-z0-9]*)([^<>\n]*?)>|<([A-Za-z][A-Za-z0-9]*)([^<>\n]*?)>")
CODE_SPAN = re.compile(r"`+[^`\n]*?`+")


def _escape_tag(m: re.Match[str]) -> str:
    tag = (m.group(2) or m.group(4) or "").lower()
    if tag in INLINE_TAGS:
        return m.group(0)
    return m.group(0).replace("<", "\\<", 1)[:-1] + "\\>"


def escape_angle_tags(line: str) -> str:
    """把非白名单的 <tag> 转义，跳过行内代码。"""
    out: list[str] = []
    pos = 0
    for m in CODE_SPAN.finditer(line):
        out.append(TAG_LIKE.sub(_escape_tag, line[pos : m.start()]))
        out.append(m.group(0))
        pos = m.end()
    out.append(TAG_LIKE.sub(_escape_tag, line[pos:]))
    return "".join(out)


def escape_outside_fences(lines: list[str]) -> list[str]:
    out: list[str] = []
    inside = False
    for line in lines:
        if line.lstrip().startswith("```"):
            inside = not inside
            out.append(line)
            continue
        out.append(line if inside else escape_angle_tags(line))
    return out


# ---------------------------------------------------------------- 页码交叉引用
#
# 印刷页码 → 章。出处：英文原书 PDF（Domain Modeling Made Functional.pdf）的
# 页脚页码逐页解析，与正文 76 处"第 N 页"全部对应（76/76 命中）；另有 8 处
# 书中自述（如"第 10 章……第 191 页"）交叉验证无误。
PAGE_TO_CHAPTER = {
    **{p: 1 for p in range(3, 25)},
    **{p: 2 for p in range(25, 43)},
    **{p: 3 for p in range(43, 59)},
    **{p: 4 for p in range(59, 77)},
    **{p: 5 for p in range(77, 103)},
    **{p: 6 for p in range(103, 119)},
    **{p: 7 for p in range(119, 147)},
    **{p: 8 for p in range(147, 161)},
    **{p: 9 for p in range(161, 191)},
    **{p: 10 for p in range(191, 221)},
    **{p: 11 for p in range(221, 239)},
    **{p: 12 for p in range(239, 265)},
    **{p: 13 for p in range(265, 285)},
}

PAGE_NO = re.compile(r"第\s*(\d+)\s*页")
# 后面紧跟（8 字以内）出现"图"的，是图引用
FIGURE_REF = re.compile(r"第\s*(\d+)\s*页(?=[^，。；：\n]{0,8}?图)")
NAMED_CHAPTER = re.compile(
    r"第\s*\d+\s*章|《[^》]{1,20}》一章|[“\"][^”\"]{1,20}[”\"]一章|\*[^*\n]{1,40}\*一章"
)
NAMED_SECTION = re.compile(
    r"(?:\*[^*\n]{1,40}\*|[“\"][^”\"\n]{1,40}[”\"])"
    r"\s*[（(]?\s*(?:[，,]\s*)?(?:见|参见)?\s*第\s*\d+\s*页"
    r"|第\s*\d+\s*页的[“\"]"
)


def ch_link(n: int) -> str:
    return f"[第 {n} 章](ch{n:02d}.md)"


# 机械替换会让这些句子读着别扭，或章名与实际 H1 不一致；只对本来就要改的行生效。
# 章名以 src/chXX.md 的 H1 为准（实现：组合成管道 / 演进设计并保持整洁 …）。
TITLE_FIXES = {
    "ch01.md": [("第13章*让设计演进并保持整洁*", "第 13 章*演进设计并保持整洁*")],
    "ch09.md": [("第7章*用管道为工作流建模*", "第 7 章*将工作流建模为管道*")],
    "ch08.md": [("第 9 章*实现：组合管道*", "第 9 章*实现：组合成管道*")],
    "ch03.md": [
        ("《实现》一章", "第 9 章*实现：组合成管道*"),
        ("《演进设计》一章", "第 13 章*演进设计并保持整洁*"),
    ],
    "ch07.md": [("“实现”一章", "第 9 章*实现：组合成管道*")],
}
PHRASE_FIXES = {
    "ch01.md": [
        (
            "第 10 章*实现：处理错误*，我们会看到",
            "第 10 章*实现：处理错误*中，我们会看到",
        )
    ],
    "ch07.md": [("[第 3 章](ch03.md)洋葱架构的", "[第 3 章](ch03.md)中洋葱架构的")],
    "ch02.md": [
        (
            "[第 12 章](ch12.md)关于持久化的章节中",
            "讲到持久化的[第 12 章](ch12.md)中",
        )
    ],
    "ch03.md": [
        (
            "[第 2 章](ch02.md)原来的工作流示意图",
            "[第 2 章](ch02.md)中原来的工作流示意图",
        )
    ],
    "ch05.md": [("*领域中的完整性与一致性*，进一步", "*领域中的完整性与一致性*中进一步")],
    "ch10.md": [("*全函数*（参见*全函数*）", "*全函数*")],
}


def _note(stats: dict[str, int], kind: str) -> None:
    stats[kind] += 1


def _fix_line(line: str, current: int, fname: str, stats: dict[str, int]) -> str:
    def target(page: str) -> int | None:
        return PAGE_TO_CHAPTER.get(int(page))

    def sub_figure(m: re.Match[str]) -> str:
        ch = target(m.group(1))
        if ch is None:
            return m.group(0)
        _note(stats, "figure")
        return "本章" if ch == current else ch_link(ch)

    line = FIGURE_REF.sub(sub_figure, line)
    if NAMED_CHAPTER.search(line):
        hits = len(PAGE_NO.findall(line))
        for _ in range(hits):
            _note(stats, "chapter")
        line = re.sub(r"[（(]\s*(?:见|参见)?\s*第\s*\d+\s*页\s*[）)]", "", line)
        line = re.sub(r"[，,]\s*(?:见|参见)?\s*第\s*\d+\s*页", "", line)
        line = re.sub(r"第\s*\d+\s*页的", "", line)
        line = re.sub(r"第\s*\d+\s*页", "", line)
    elif NAMED_SECTION.search(line):
        hits = len(PAGE_NO.findall(line))
        for _ in range(hits):
            _note(stats, "section")
        line = re.sub(r"[，,]\s*(?:见|参见)\s*第\s*\d+\s*页", "", line)
        line = re.sub(r"[，,]\s*第\s*\d+\s*页", "", line)
        line = re.sub(r"[（(]\s*(?:见|参见)?\s*第\s*\d+\s*页\s*[）)]", "", line)
        line = re.sub(r"第\s*\d+\s*页的(?=[“\"])", "", line)
        line = re.sub(r"第\s*\d+\s*页", "", line)
    else:
        def sub_plain(m: re.Match[str]) -> str:
            ch = target(m.group(1))
            if ch is None:
                return m.group(0)
            _note(stats, "plain")
            return "本章" if ch == current else ch_link(ch)

        line = PAGE_NO.sub(sub_plain, line)

    for old, new in TITLE_FIXES.get(fname, ()):
        line = line.replace(old, new)
    for old, new in PHRASE_FIXES.get(fname, ()):
        line = line.replace(old, new)
    return line


# PDF 插图里的铁轨/横线是矢量矩形，压在图注文字的 bbox 上，pymupdf4llm 把它
# 误判成 Strikethrough，于是把图注拆成 ~~…~~ 碎片塞进正文（PDF 的 StrikeOut
# 注解数为 0，不是真的删除线）。按内容签名定点清理：签名对不上就直接失败，
# 免得源文件一变就静默漏掉；其余行只做通用防御，剥标记留文字。
STRIKE_OPS: dict[str, list[tuple[str, str | None]]] = {
    "ch04.md": [
        ("~~<mark>变</mark>~~ ~~<mark>换</mark>~~", None),  # 图注碎片，PNG -0072-01 紧随其后
        ("有效输入的集合 ~~函数~~", None),  # 同一张图，PNG -0074-02/03 覆盖
    ],
    "ch08.md": [
        ("~~底层~~ ~~<mark>操作</mark>~~", None),  # PNG -0166-02
    ],
    "ch13.md": [
        # 这一页的图是纯矢量、没导出 PNG（见 assets/images），碎片行直接换成这张图 +
        # 一句说明；说明只复述上下文已有的关系，不新增说法。
        (
            "~~变~~ 换后的工作流",
            "![工作流函数 → 营业时间限定的变换器 → 变换后的工作流函数]"
            "(images/ch13-transformer-diagram.png)\n\n"
            "营业时间限定的变换器把工作流函数包装成变换后的工作流函数，"
            "非营业时间调用会报错。",
        ),
    ],
}


def strip_strike_debris(
    body: list[str], fname: str, stats: dict[str, int]
) -> list[str]:
    pending = list(STRIKE_OPS.get(fname, []))
    out: list[str] = []
    in_code = False
    for line in body:
        if line.lstrip().startswith("```"):
            in_code = not in_code
        drop = False
        extra: list[str] = []
        if not in_code:
            for i, (sig, repl) in enumerate(pending):
                if sig in line:
                    pending.pop(i)
                    if repl is None:
                        drop = True
                        stats["drop"] += 1
                    else:
                        parts = repl.split("\n")
                        line = parts[0]
                        extra = parts[1:]
                        stats["replace"] += 1
                    break
            else:
                if "~~" in line:  # 通用防御：别的书踩同一个坑时至少不划掉文字
                    line = line.replace("~~", "")
                    stats["marker"] += 1
        if not drop:
            out.append(line)
            out.extend(extra)
    if pending:
        raise SystemExit(f"{fname}: 删除线碎片签名没匹配到，源文件变了？{pending!r}")
    return out


def fix_page_refs(
    body: list[str], chapter_no: int, fname: str, stats: dict[str, int]
) -> list[str]:
    """把"第 N 页"换成"本章 / [第 X 章](chXX.md)"，图引用保留"图"。"""
    return [
        _fix_line(line, chapter_no, fname, stats) if PAGE_NO.search(line) else line
        for line in body
    ]


# ---------------------------------------------------------------- 脚注
#
# 原译文把页尾注释写成"注 N：URL"或"1. URL"列表项，正文里留下裸数字角标。
# 这里统一转成 mdBook（pulldown-cmark）原生脚注：[^N] + [^N]: <URL>。
# 注意执行顺序：必须在 escape_angle_tags 之后，否则 <URL> 的尖括号会被转义。

DEF_NOTE = re.compile(r"^\s*注\s*(\d+)\s*[：:]\s*(\S+)\s*$")
DEF_LIST = re.compile(r"^\s*(\d+)\.\s+(https?://\S+)\s*$")
URL_TAIL = re.compile(r"[，。、；;）)\s]+$")

# 本章有角标、译文里却没有 URL 的注释。URL 全部来自英文原书 PDF 页脚
# （pymupdf 逐页抠取，见报告），其中 ch10:1 与 ch13:2 是规格里漏数的两条。
FOOTNOTE_BACKFILL: dict[str, dict[int, str]] = {
    "foreword.md": {1: "https://pragprog.com/titles/swdddf/source_code"},
    "ch03.md": {
        2: "https://www.martinfowler.com/bliki/MicroservicePremium.html",
        6: "https://www.infoq.com/articles/consumer-driven-contracts",
    },
    "ch06.md": {
        1: "https://fsprojects.github.io/FSharpx.Collections/",
        2: "http://www.enterpriseintegrationpatterns.com/ramblings/18_starbucks.html",
    },
    "ch10.md": {
        1: "https://fsharpforfunandprofit.com/posts/elevated-world-4/",
        2: "https://fsharpforfunandprofit.com/posts/elevated-world-3/#validation",
    },
    "ch12.md": {
        1: "http://microservices.io/patterns/data/event-sourcing.html",
        6: "http://fsprojects.github.io/FSharp.Data.SqlClient/",
    },
    "ch13.md": {2: "https://en.wikipedia.org/wiki/Buy_one,_get_one_free"},
}

# 角标与正文之间被空格/逗号隔开的两处，以及 ch13 被排版成孤立列表项的 "- 2)"。
SPACED_BADGES: dict[str, list[tuple[str, str, int]]] = {
    "ch03.md": [("*消费者驱动契约* 6", "*消费者驱动契约*[^6]", 6)],
    "ch13.md": [("*活动模式* 1", "*活动模式*[^1]", 1)],
}
CODE_SPLIT = re.compile(r"(`+[^`\n]*?`+)")
# 裸数字角标：紧跟在非空白字符后，后面是空白/标点；
# 编号必须在本章定义集合里，否则可能误伤 C4、F# 4.1、add1 之类正文。
ATTACHED_BADGE = re.compile(r"(?<=[^\s\d])(\d+)(?=[\s。，、）)*（]|$)")


def _map_outside_code(line: str, fn: "object") -> str:
    parts = CODE_SPLIT.split(line)
    return "".join(p if i % 2 else fn(p) for i, p in enumerate(parts))  # type: ignore[operator]


def _convert_badges(
    line: str, defs: dict[int, str], refs: set[int], fname: str, stats: dict[str, int]
) -> str:
    def noteref(m: re.Match[str]) -> str:
        n = int(m.group(1))
        if n not in defs:
            return m.group(0)
        refs.add(n)
        _note(stats, "note_badge")
        return f"[^{n}]"

    def sup(m: re.Match[str]) -> str:
        n = int(m.group(1))
        if n not in defs:
            return m.group(0)
        refs.add(n)
        _note(stats, "sup_badge")
        return f"[^{n}]"

    line = _map_outside_code(line, lambda s: re.sub(r"（注\s*(\d+)）", noteref, s))
    line = _map_outside_code(line, lambda s: re.sub(r"<sup>(\d+)</sup>", sup, s))

    for old, new, n in SPACED_BADGES.get(fname, ()):
        if old in line:
            line = line.replace(old, new)
            refs.add(n)
            _note(stats, "bare_badge")

    def attached(text: str) -> str:
        def repl(m: re.Match[str]) -> str:
            n = int(m.group(1))
            if n not in defs:
                return m.group(0)
            before = text[: m.start()]
            word = re.search(r"[A-Za-z_][A-Za-z0-9_]*$", before)
            if (word.group(0) if word else "") + m.group(1) in {"C4", "add1"}:
                return m.group(0)
            if before.endswith(".") and len(before) > 1 and before[-2].isdigit():
                return m.group(0)  # 4.1 / 1.5 这类版本号与小数
            if text[m.end() : m.end() + 6].startswith(" 是 int"):
                return m.group(0)  # "例如，1 是 int 类型的成员"
            refs.add(n)
            _note(stats, "bare_badge")
            return f"[^{n}]"

        return ATTACHED_BADGE.sub(repl, text)

    return _map_outside_code(line, attached)


def convert_footnotes(
    body: list[str], fname: str, stats: dict[str, int]
) -> tuple[list[str], dict[int, str]]:
    defs: dict[int, str] = {}
    out: list[str] = []
    is_def: list[bool] = []
    for line in body:
        m = DEF_NOTE.match(line) or DEF_LIST.match(line)
        if m:
            n, url = int(m.group(1)), URL_TAIL.sub("", m.group(2))
            defs[n] = url
            out.append(f"[^{n}]: <{url}>")
            is_def.append(True)
            _note(stats, "def")
        else:
            out.append(line)
            is_def.append(False)

    for n, url in FOOTNOTE_BACKFILL.get(fname, {}).items():
        if n not in defs:
            defs[n] = url
            out.append(f"[^{n}]: <{url}>")
            is_def.append(True)
            _note(stats, "backfill")

    refs: set[int] = set()
    if fname == "ch13.md":
        # 脚注 2 被译文排成了一个孤立的列表项
        kept = [(ln, d) for ln, d in zip(out, is_def) if ln.strip() != "- 2)"]
        out = [ln for ln, _ in kept]
        is_def = [d for _, d in kept]
        out = [ln.replace("（BOGOF）", "（BOGOF）[^2]") for ln in out]
        refs.add(2)
        _note(stats, "bare_badge")
    inside = False
    for i, line in enumerate(out):
        if line.lstrip().startswith("```"):
            inside = not inside
            continue
        if inside or is_def[i] or line.startswith("#"):
            continue
        out[i] = _convert_badges(line, defs, refs, fname, stats)

    unused = set(defs) - refs
    if unused:  # mdBook 会静默丢弃没人引用的定义，这里直接删掉并计数
        kept = []
        for line, d in zip(out, is_def):
            m = re.match(r"^\[\^(\d+)\]:", line) if d else None
            if m and int(m.group(1)) in unused:
                continue
            kept.append(line)
        out = kept
        stats["dropped_defs"] += len(unused)
        defs = {n: u for n, u in defs.items() if n in refs}

    missing = sorted(refs - set(defs))
    if missing:
        raise SystemExit(f"{fname}: 角标 {missing} 没有定义")

    labels = sorted(defs)
    if labels != list(range(1, len(labels) + 1)):
        raise SystemExit(f"{fname}: 脚注编号不连续 {labels}")
    return out, defs


def split_sections(lines: list[str]) -> list[tuple[str, int, int]]:
    """按一级标题切段，返回 (标题, 起始行, 结束行) —— 0-based，左闭右开。"""
    heads = [
        (i, ln[2:].strip())
        for i, ln in enumerate(lines)
        if ln.startswith("# ")
    ]
    if not heads:
        raise SystemExit("output.md 里没有一级标题")
    sections: list[tuple[str, int, int]] = []
    if heads[0][0] > 0:
        sections.append(("封面", 0, heads[0][0]))
    for idx, (start, title) in enumerate(heads):
        end = heads[idx + 1][0] if idx + 1 < len(heads) else len(lines)
        sections.append((title, start, end))
    return sections


# OCR 把两条索引粘在同一行时补回断行（页码也归属后一条）。
OCR_ENTRY_SPLITS = {
    "I/O（输入/输出），*参见*输入/输出（I/O） 标识": [
        "I/O（输入/输出），*参见*输入/输出（I/O）",
        "标识",
    ],
}


def strip_page_refs(text: str) -> list[str]:
    """删掉索引行里的页码，按原分隔拆成词条列表。"""
    marked = PAGE_REF.sub("\x00", text).replace("；", "\x00").replace(";", "\x00")
    chunks = [c.strip(" \t，,、；;：") for c in marked.split("\x00")]
    out: list[str] = []
    for c in chunks:
        if not c or re.fullmatch(r"[\s,，、；;]*", c):
            continue
        c = c.replace(", ", "，")  # OCR 留下的英文逗号分隔符
        out.extend(OCR_ENTRY_SPLITS.get(c, [c]))
    return out


def build_index(lines: list[str], start: int, end: int) -> tuple[list[str], dict[str, int]]:
    stats = {"groups": 0, "entries": 0, "dropped_pages": 0, "dupes": 0, "empty_groups": 0}
    # 索引止于致谢/广告页
    body = lines[start:end]
    for i, ln in enumerate(body):
        if ln.startswith("#### 谢谢"):
            body = body[:i]
            break
    out: list[str] = []
    group: str | None = None
    seen: set[str] = set()
    entries: list[str] = []

    def flush() -> None:
        nonlocal entries
        if group is None:
            return
        if not entries:
            stats["empty_groups"] += 1
            return
        out.append(f"## {group}")
        out.append("")
        out.extend(f"- {e}" for e in entries)
        out.append("")
        entries = []

    for raw in body:
        line = raw.rstrip()
        if line.startswith("## "):
            flush()
            heading = PAGE_REF.sub("", line[3:]).strip(" ，,、；;：")
            stats["groups"] += 1
            if not heading:
                group = None
                continue
            group = heading
            seen = set()
            continue
        if not line.strip():
            continue
        if group is None:
            continue
        for entry in strip_page_refs(line):
            if entry in seen:
                stats["dupes"] += 1
                continue
            seen.add(entry)
            entries.append(entry)
            stats["entries"] += 1
    flush()
    return out, stats


def main() -> int:
    lines = SOURCE.read_text(encoding="utf-8").splitlines()
    sections = split_sections(lines)
    SRC.mkdir(parents=True, exist_ok=True)

    part_of: dict[str, str] = {}
    current_part = ""
    chapters: list[tuple[str, str, str]] = []  # (file, title, part)
    others: list[tuple[str, str]] = []  # (file, title) 非章
    index_lines: list[str] = []
    report: list[str] = []
    fence_stats = {"opened": 0, "labelled": 0, "bare": 0}
    page_stats = {"chapter": 0, "section": 0, "figure": 0, "plain": 0}
    fn_stats = {"def": 0, "backfill": 0, "dropped_defs": 0,
                "note_badge": 0, "sup_badge": 0, "bare_badge": 0}
    cov_stats = {"def": 0}
    strike_stats = {"drop": 0, "replace": 0, "marker": 0}
    rejoin_stats: dict[str, int] = {}
    indent_stats: dict[str, int] = {}
    restore_stats: dict[str, int] = {}

    for title, start, end in sections:
        if title == "索引":
            index_lines, _istats = build_index(lines, start, end)
            others.append(("index.md", "索引"))
            continue
        part_match = re.match(r"第(.+)部分\s*(.*)", title)
        if part_match:
            current_part = title
            continue
        body = lines[start:end]
        chapter_no = None
        if title.startswith("第") and "章" in title:
            chapter_no = int(re.search(r"第(\d+)章", title).group(1))
            body = fix_page_refs(body, chapter_no, f"ch{chapter_no:02d}.md", page_stats)
        body, stats = add_fence_langs(body)
        # 分块合并与缩进修复必须早于 escape_outside_fences：
        # 夹层碎片要按原字符放进代码围栏，不能先被转义成 &lt; 之类。
        rejoin_name = (
            f"ch{chapter_no:02d}.md" if chapter_no is not None
            else ("foreword.md" if title == "前言" else "cover.md")
        )
        body = rejoin_split_listings(body, rejoin_name, rejoin_stats)
        body = fix_fsharp_bar_indent(body, rejoin_name, indent_stats)
        body = escape_outside_fences(body)
        for k in fence_stats:
            fence_stats[k] += stats[k]
        strike_name = (
            f"ch{chapter_no:02d}.md" if chapter_no is not None
            else ("foreword.md" if title == "前言" else "")
        )
        body = strip_strike_debris(body, strike_name, strike_stats)
        if title == "前言":
            others.append(("foreword.md", title))
            body, _defs = convert_footnotes(body, "foreword.md", fn_stats)
            text = "\n".join(body).strip() + "\n"
            (SRC / "foreword.md").write_text(text, encoding="utf-8")
            continue
        if chapter_no is not None:
            fname = f"ch{chapter_no:02d}.md"
            chapters.append((fname, title, current_part))
            body, _defs = convert_footnotes(body, fname, fn_stats)
            body = restore_flattened_listings(body, fname, restore_stats)
            text = "\n".join(body).strip() + "\n"
            (SRC / fname).write_text(text, encoding="utf-8")
            continue
        if title == "封面":
            # 封面唯一的注释是行内的 pragprog 链接，走脚注：
            # 定义必须在 escape_outside_fences 之后再写，否则 <…> 会被转义。
            text = "\n".join(body)
            text = text.replace(" _https://pragprog.com_", "[^1]").replace(
                "_https://pragprog.com_", "[^1]"
            )
            text = text.strip() + "\n\n[^1]: <https://pragprog.com>\n"
            # 封面没有自己的一级标题，补一个当页面标题
            text = "# 领域建模：函数式方法\n\n" + text
            (SRC / "cover.md").write_text(text, encoding="utf-8")
            others.append(("cover.md", "封面"))
            cov_stats["def"] += 1
            continue
        raise SystemExit(f"未识别的一级标题：{title!r}")

    (SRC / "index.md").write_text(
        "# 索引\n\n" + "\n".join(index_lines).strip() + "\n", encoding="utf-8"
    )

    if restore_stats.get("total", 0) != len(LISTING_RESTORES):
        raise SystemExit(
            f"[restore] 只复原了 {restore_stats.get('total', 0)} 处清单，"
            f"应为 {len(LISTING_RESTORES)} 处"
        )

    # 图片
    if (SRC / "images").exists():
        shutil.rmtree(SRC / "images")
    shutil.copytree(IMAGES, SRC / "images")
    if ASSETS.is_dir():
        for extra_img in sorted(ASSETS.glob("*.png")):
            shutil.copy2(extra_img, SRC / "images" / extra_img.name)

    # SUMMARY.md
    summary = ["# Summary", "", "[封面](cover.md)", "[前言](foreword.md)", ""]
    part_names: list[str] = []
    for _f, _t, p in chapters:
        if p and p not in part_names:
            part_names.append(p)
    for p in part_names:
        summary += [f"# {p}", ""]
        summary += [f"- [{t}]({f})" for f, t, cp in chapters if cp == p]
        summary.append("")
    summary += ["# 索引", "", "[索引](index.md)", ""]
    (SRC / "SUMMARY.md").write_text("\n".join(summary), encoding="utf-8")

    # 页码交叉引用报告（只报告不改）
    for fname, _t, _p in chapters + [("foreword.md", "前言", "")]:
        path = SRC / fname
        for i, ln in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for m in re.finditer(r"[^。；\n]*第\s*\d+\s*页[^。；\n]*", ln):
                snippet = m.group(0).strip()
                if snippet:
                    report.append(f"{fname}:{i}: {snippet}")
    REPORT.write_text("\n".join(report) + "\n", encoding="utf-8")

    print(f"source lines       : {len(lines)}")
    print(f"h1 sections        : {len(sections)}")
    print(f"chapter files      : {len(chapters)} + cover/foreword/index = {len(chapters) + 3}")
    print(f"parts              : {part_names}")
    print(f"fences opened      : {fence_stats['opened']} labelled={fence_stats['labelled']} bare={fence_stats['bare']}")
    print(f"images copied      : {len(list((SRC / 'images').iterdir()))}")
    print(f"index groups/items : {sum(1 for l in index_lines if l.startswith('## '))} / {sum(1 for l in index_lines if l.startswith('- '))}")
    print(f"page refs reported : {len(report)} residual -> {REPORT.relative_to(PROJECT)}")
    print(f"page refs fixed    : {page_stats} (attached figure/plain are both figures or links)")
    print(f"footnotes          : defs={fn_stats['def']} backfill={fn_stats['backfill']} "
          f"cover=1 dropped={fn_stats['dropped_defs']}")
    print(f"footnote badges    : attached={fn_stats['bare_badge']} note={fn_stats['note_badge']} "
          f"sup={fn_stats['sup_badge']}")
    hits = strike_stats["drop"] + strike_stats["replace"]
    if hits != 4:
        raise SystemExit(f"删除线碎片定点处理命中 {hits} 处，应为 4 处 —— 源文件变了？")
    print(f"strike debris      : drop={strike_stats['drop']} replace={strike_stats['replace']} "
          f"markers-stripped={strike_stats['marker']}")
    print(f"restored listings  : {restore_stats.get('total', 0)} "
          f"{dict(sorted((k, v) for k, v in restore_stats.items() if k != 'total'))}")
    print(f"rejoined listings  : {rejoin_stats.get('total', 0)} "
          f"{dict(sorted((k, v) for k, v in rejoin_stats.items() if k != 'total'))}")
    print(f"fsharp bar indent  : {indent_stats.get('total', 0)} "
          f"{dict(sorted((k, v) for k, v in indent_stats.items() if k != 'total'))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
