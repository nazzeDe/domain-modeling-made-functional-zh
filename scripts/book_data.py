"""随书数据表：页码映射、跨页清单复原签名、脚注缺号补全、闸门白名单。

这里只有字面量，没有逻辑。改这些表等于改输出，改完要对比 `src/*.md` 的字节。
"""

from __future__ import annotations

# 代码排版闸门：白名单只放"核对过 PDF、原书本来如此"的项，目前为空。
# 列表项正文以这些记号开头就是代码，不管被切成了几段。
CODE_IN_LIST_PREFIXES = (
    "let ", "|>", "| ", "type ", "match ", "//", "and ", "if ", "else",
    "module ", "open ", "member ", "[<", "{", "return ", "do ",
)
CODE_IN_LIST_WHITELIST: list[tuple[str, str]] = []
LONG_PRE_LIMIT = 110
LONG_PRE_WHITELIST: list[tuple[str, str]] = []

# 印刷页码 → 章，闭区间 (lo, hi, chapter)。出处：英文原书 PDF 页脚逐页解析，
# 与正文 76 处"第 N 页"76/76 对上；另有 8 处书中自述交叉验证。
PAGE_RANGES = [
    (3, 24, 1),
    (25, 42, 2),
    (43, 58, 3),
    (59, 76, 4),
    (77, 102, 5),
    (103, 118, 6),
    (119, 146, 7),
    (147, 160, 8),
    (161, 190, 9),
    (191, 220, 10),
    (221, 238, 11),
    (239, 264, 12),
    (265, 284, 13),
]
PAGE_TO_CHAPTER = {n: ch for lo, hi, ch in PAGE_RANGES for n in range(lo, hi + 1)}

# 章名与实际 H1 不一致的订正；只在被页码改动波及的行上生效。
TITLE_FIXES = {
    'ch01.md': [
        ('第13章*让设计演进并保持整洁*', '第 13 章*演进设计并保持整洁*'),
    ],
    'ch09.md': [
        ('第7章*用管道为工作流建模*', '第 7 章*将工作流建模为管道*'),
    ],
    'ch08.md': [
        ('第 9 章*实现：组合管道*', '第 9 章*实现：组合成管道*'),
    ],
    'ch03.md': [
        ('《实现》一章', '第 9 章*实现：组合成管道*'),
        ('《演进设计》一章', '第 13 章*演进设计并保持整洁*'),
    ],
    'ch07.md': [
        ('“实现”一章', '第 9 章*实现：组合成管道*'),
    ],
}

# 机械替换后读着别扭的句子，逐条改成通顺说法。
PHRASE_FIXES = {
    'ch01.md': [
        ('第 10 章*实现：处理错误*，我们会看到', '第 10 章*实现：处理错误*中，我们会看到'),
    ],
    'ch07.md': [
        ('[第 3 章](ch03.md)洋葱架构的', '[第 3 章](ch03.md)中洋葱架构的'),
    ],
    'ch02.md': [
        ('[第 12 章](ch12.md)关于持久化的章节中', '讲到持久化的[第 12 章](ch12.md)中'),
    ],
    'ch03.md': [
        ('[第 2 章](ch02.md)原来的工作流示意图', '[第 2 章](ch02.md)中原来的工作流示意图'),
    ],
    'ch05.md': [
        ('*领域中的完整性与一致性*，进一步', '*领域中的完整性与一致性*中进一步'),
    ],
    'ch10.md': [
        ('*全函数*（参见*全函数*）', '*全函数*'),
    ],
}

# PDF 矢量横线压在图注 bbox 上，被 pymupdf4llm 误判成删除线，把图注拆成 ~~…~~ 碎片
# （PDF 的 StrikeOut 注解为 0，不是真删除线）。按内容签名定点处理：None = 整行删除，
# 字符串 = 换成这行。
STRIKE_OPS: dict[str, list[tuple[str, str | None]]] = {
    'ch04.md': [
        ('~~<mark>变</mark>~~ ~~<mark>换</mark>~~', None),
        ('有效输入的集合 ~~函数~~', None),
    ],
    'ch08.md': [
        ('~~底层~~ ~~<mark>操作</mark>~~', None),
    ],
    'ch13.md': [
        (
            '~~变~~ 换后的工作流',
            """![工作流函数 → 营业时间限定的变换器 → 变换后的工作流函数](images/ch13-transformer-diagram.png)

营业时间限定的变换器把工作流函数包装成变换后的工作流函数，非营业时间调用会报错。""",
        ),
    ],
}

# 被排成"列表项 + 半截围栏"的清单：正文逐行取自英文原书 PDF 的等宽字体区域，缩进由
# x 偏移 / 4.69pt 推出，不是去标记猜的。签名对不上或条数不符就退出，不静默跳过。
LISTING_RESTORES: dict[str, list[dict]] = {
    'ch04.md': [
        {
            'first': '`type` `AppleVariety =`',
            'last': '| Bing',
            'close_fence': True,
            'body': """
```fsharp
type AppleVariety =
  | GoldenDelicious
  | GrannySmith
  | Fuji
type BananaVariety =
  | Cavendish
  | GrosMichel
  | Manzano
type CherryVariety =
  | Montmorency
  | Bing
```
""",
        },
        {
            'first': '- **`let`** `printQuantity aOrderQty =` **`match`** `aOrderQty` **`with`**',
            'last': '- `| KilogramQuantity kgQty -> printfn` _`"%g kg"`_ `kgQty`',
            'check': 'printfn "%g kg" kgQty',
            'body': """
```fsharp
let printQuantity aOrderQty =
  match aOrderQty with
  | UnitQuantity uQty ->
    printfn "%i units" uQty
  | KilogramQuantity kgQty ->
    printfn "%g kg" kgQty
```
""",
        },
    ],
    'ch09.md': [
        {
            'first': '- **`let`** `placeOrder unvalidatedOrder = unvalidatedOrder`',
            'last': '- `|> createEvents`',
            'body': """
```fsharp
let placeOrder unvalidatedOrder =
  unvalidatedOrder
  |> validateOrder
  |> priceOrder
  |> acknowledgeOrder
  |> createEvents
```
""",
        },
        {
            'first': '- **`let`** `validateOrder : ValidateOrder =`',
            'last': '- _`// but here has type int`_',
            'body': """
```fsharp
let validateOrder : ValidateOrder =
  fun checkProductCodeExists checkAddressExists unvalidatedOrder ->
    if checkProductCodeExists 42 then
      // compiler error ^
      // This expression was expected to have type ProductCode
      // but here has type int
```
""",
        },
        {
            'first': '- **`let`** `toProductCode (checkProductCodeExists:CheckProductCodeExists) productCode = productCode`',
            'last': '- _`// returns a bool :(`_',
            'body': """
```fsharp
let toProductCode (checkProductCodeExists:CheckProductCodeExists) productCode =
  productCode
  |> ProductCode.create
  |> checkProductCodeExists
  // returns a bool :(
```
""",
        },
        {
            'first': '- **`let`** `convertToPassthru checkProductCodeExists productCode =`',
            'last': 'failwith "Invalid Product Code"',
            'close_fence': True,
            'body': """
```fsharp
let convertToPassthru checkProductCodeExists productCode =
  if checkProductCodeExists productCode then
    productCode
  else
    failwith "Invalid Product Code"
```
""",
        },
        {
            'first': '- **`let`** `placeOrder : PlaceOrderWorkflow =`',
            'last': '- `|> createEvents`',
            'body': """
```fsharp
let placeOrder : PlaceOrderWorkflow =
  fun unvalidatedOrder ->
    unvalidatedOrder
    |> validateOrder
    |> priceOrder
    |> acknowledgeOrder
    |> createEvents
```
""",
        },
        {
            'first': '`let` `placeOrder : PlaceOrderWorkflow =`',
            'last': '- _`// 返回工作流函数`_',
            'close_fence': True,
            'body': """
```fsharp
let placeOrder : PlaceOrderWorkflow =
  // set up local versions of the pipeline stages
  // using partial application to bake in the dependencies
  let validateOrder =
    validateOrder checkProductCodeExists checkAddressExists
  let priceOrder =
    priceOrder getProductPrice
  let acknowledgeOrder =
    acknowledgeOrder createAcknowledgmentLetter sendAcknowledgment
  // return the workflow function
  fun unvalidatedOrder ->
    // compose the pipeline from the new one-parameter functions
    unvalidatedOrder
    |> validateOrder
    |> priceOrder
    |> acknowledgeOrder
    |> createEvents
```
""",
        },
        {
            'first': '- **`let`** `toCustomerInfo (customer:UnvalidatedCustomerInfo) : CustomerInfo =`',
            'last': 'customerInfo',
            'close_fence': True,
            'check': 'let emailAddress = customer.EmailAddress |> EmailAddress.create',
            'body': """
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
        },
        {
            'first': '- **`let`** `toProductCode (checkProductCodeExists:CheckProductCodeExists) productCode =`',
            'last': '|> checkProduct',
            'close_fence': True,
            'check': 'predicateToPassthru errorMsg checkProductCodeExists productCode',
            'body': """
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
        },
        {
            'first': '- _`/// Transform a ValidatedOrderLine to a PricedOrderLine`_',
            'last': '}',
            'close_fence': True,
            'check': 'LinePrice = linePrice',
            'body': """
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
        },
        {
            'first': 'type CheckAddressExists =',
            'last': 'CheckProductCodeExists // dependency -> CheckAddressExists // AsyncResult dependency -> UnvalidatedOrder // input -> AsyncResult<ValidatedOrder,ValidationError list > // output',
            'check': '-> AsyncResult<ValidatedOrder,ValidationError list>  // output',
            'body': """
type CheckAddressExists =
  UnvalidatedAddress -> AsyncResult<CheckedAddress,AddressValidationError>
type ValidateOrder =
  CheckProductCodeExists    // dependency
  -> CheckAddressExists     // AsyncResult dependency
  -> UnvalidatedOrder       // input
  -> AsyncResult<ValidatedOrder,ValidationError list>  // output
""",
        },
        {
            'single': True,
            'first': 'UnvalidatedAddress -> CheckedAddress',
            'check': '  UnvalidatedAddress -> CheckedAddress',
            'body': """
  UnvalidatedAddress -> CheckedAddress
""",
        },
        {
            'single': True,
            'first': 'CheckProductCodeExists // dependency -> CheckAddressExists // dependency -> UnvalidatedOrder // input -> ValidatedOrder // output',
            'check': '-> ValidatedOrder        // output',
            'body': """
  CheckProductCodeExists    // dependency
  -> CheckAddressExists     // dependency
  -> UnvalidatedOrder       // input
  -> ValidatedOrder         // output
""",
        },
        {
            'first': 'let app : WebPart =',
            'last': '// set up the routing',
            'extend_to_fence': True,
            'check': '>=> postEvents       // post the events onto queues',
            'body': """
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
        },
    ],
    'ch10.md': [
        {
            'first': '- **`type`** `CheckAddressExists = UnvalidatedAddress -> Result<CheckedAddress,AddressValidationError>`',
            'last': '| AddressNotFound of string',
            'close_fence': True,
            'body': """
```fsharp
type CheckAddressExists =
  UnvalidatedAddress -> Result<CheckedAddress,AddressValidationError>
and AddressValidationError =
  | InvalidFormat of string
  | AddressNotFound of string
```
""",
        },
        {
            'first': '- _`// Adapted to return a PlaceOrderError`_',
            'last': '- `|> Result.mapError PlaceOrderError.Pricing`',
            'body': """
```fsharp
// Adapted to return a PlaceOrderError
let validateOrderAdapted input =
  input
  |> validateOrder // the original function
  |> Result.mapError PlaceOrderError.Validation
// Adapted to return a PlaceOrderError
let priceOrderAdapted input =
  input
  |> priceOrder // the original function
  |> Result.mapError PlaceOrderError.Pricing
```
""",
        },
        {
            'first': '- _`// string -> unit`_',
            'last': 'printfn "ERROR %s" msg',
            'close_fence': True,
            'body': """
```fsharp
// string -> unit
let logError msg =
  printfn "ERROR %s" msg
```
""",
        },
        {
            'nth': 1,
            'first': '- **`let`** `validateOrder unvalidatedOrder =`',
            'last': '// etc',
            'close_fence': True,
            'check': '| ?: AuthenticationException -> Error "bad credentials"',
            'body': """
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
        },
        {
            'first': '- **`let`** `functionAWithFruitError input = input`',
            'last': '- `|> Result.mapError AppleErrorCase`',
            'check': '|> Result.mapError AppleErrorCase',
            'body': """
```fsharp
let functionAWithFruitError input =
  input
  |> functionA
  |> Result.mapError AppleErrorCase
```
""",
        },
        {
            'first': '- _`// type of functionA`_',
            'last': '// type of functionAWithFruitError Apple -> Result<Bananas,FruitError>',
            'close_fence': True,
            'check': '// type of functionAWithFruitError',
            'body': """
```fsharp
// type of functionA
Apple -> Result<Bananas,AppleError>
// type of functionAWithFruitError
Apple -> Result<Bananas,FruitError>
```
""",
        },
        {
            'first': '- **`let`** `validateOrder unvalidatedOrder =`',
            'last': '- **`let`** `shippingAddress = ... create` **`and`** `validate shippingAddress...` _`// etc`_',
            'check': '(or throw exception)',
            'body': """
```fsharp
let validateOrder unvalidatedOrder =
  let orderId = ... create order id (or throw exception)
  let customerInfo = ... create info (or throw exception)
  let shippingAddress = ... create and validate shippingAddress...
  // etc
```
""",
        },
        {
            'first': '- **`let`** `placeOrder unvalidatedOrder = result {` **`let`** `! validatedOrder = validateOrder unvalidatedOrder` **`let`** `! pricedOrder = priceOrder validatedOrder`',
            'last': '}',
            'close_fence': True,
            'check': 'let! pricedOrder = priceOrder validatedOrder',
            'body': """
```fsharp
let placeOrder unvalidatedOrder = result {
  let! validatedOrder = validateOrder unvalidatedOrder
  let! pricedOrder = priceOrder validatedOrder
  ...
  return ...
  }
```
""",
        },
        {
            'single': True,
            'first': 'let priceOrder input = result { let ! pricedOrder = ... return pricedOrder }',
            'check': 'let! pricedOrder = ...',
            'body': """
let priceOrder input = result {
  let! pricedOrder = ...
  return pricedOrder
  }
""",
        },
    ],
    'ch12.md': [
        {
            'first': '- _`// do first call`_ `markAsFullyPaid connection invoiceId`',
            'last': '| Ok _ -> ...',
            'close_fence': True,
            'check': 'unmarkAsFullyPaid connection invoiceId',
            'body': """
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
        },
        {
            'first': '- **`let`** `convertSingleDbRecord tableName idValue records toDomain =` **`match`** `records` **`with`**',
            'last': '- **`let`** `msg = sprintf` _`"Multiple records found. Table=%s Id=%A"`_ `tableName idValue raise (DatabaseError msg)`',
            'check': '| [dbRecord] ->',
            'body': """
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
        },
        {
            'first': '- **`let`** `readOneCustomer (productionConnection:SqlConnection) (CustomerId customerId) =` **`use`** `cmd =` **`new`** `ReadOneCustomer(productionConnection)` **`let`** `tableName =` _`"Customer"`_',
            'last': 'convertSingleDbRecord tableName customerId records toDomain',
            'close_fence': True,
            'check': 'convertSingleDbRecord tableName customerId records toDomain',
            'body': """
```fsharp
let readOneCustomer (productionConnection:SqlConnection) (CustomerId customerId) =
  use cmd = new ReadOneCustomer(productionConnection)
  let tableName = "Customer"
  let records = cmd.Execute(customerId = customerId) |> Seq.toList
  convertSingleDbRecord tableName customerId records toDomain
```
""",
        },
        {
            'first': '- **`let`** `readOneContact (productionConnection:SqlConnection) (ContactId contactId) =` **`use`** `cmd =` **`new`** `ReadOneContact(productionConnection)` **`let`** `tableName =` _`"ContactInfo"`_',
            'last': 'convertSingleDbRecord tableName contactId records toDomain',
            'close_fence': True,
            'check': 'convertSingleDbRecord tableName contactId records toDomain',
            'body': """
```fsharp
let readOneContact (productionConnection:SqlConnection) (ContactId contactId) =
  use cmd = new ReadOneContact(productionConnection)
  let tableName = "ContactInfo"
  let records = cmd.Execute(contactId = contactId) |> Seq.toList
  convertSingleDbRecord tableName contactId records toDomain
```
""",
        },
        {
            'first': 'type DbReadError =',
            'last': 'raise (DatabaseError msg)',
            'check': '| MissingRecord of string',
            'body': """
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
        },
    ],
    'ch13.md': [
        {
            'first': '`type` `ShippingMethod =`',
            'last': '- **`type`** `PricedOrderWithShippingMethod = { ShippingInfo : ShippingInfo PricedOrder : PricedOrder }`',
            'body': """
```fsharp
type ShippingMethod =
  | PostalService
  | Fedex24
  | Fedex48
  | Ups48
type ShippingInfo = {
  ShippingMethod : ShippingMethod
  ShippingCost : Price
  }
type PricedOrderWithShippingMethod = {
  ShippingInfo : ShippingInfo
  PricedOrder : PricedOrder
  }
```
""",
        },
        {
            'first': '- **`let`** `(|UsLocalState|UsRemoteState|International|) address =` **`if`** `address.Country =` _`"US"`_ **`then match`** `address.State` **`with`**',
            'last': 'International',
            'close_fence': True,
            'check': '| "CA" | "OR" | "AZ" | "NV" ->',
            'body': """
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
        },
        {
            'first': '`type` `PlaceOrderEvent =`',
            'last': '- `| AcknowledgmentSent` **`of`** `OrderAcknowledgmentSent`',
            'check': '| AcknowledgmentSent of OrderAcknowledgmentSent',
            'body': """
```fsharp
type PlaceOrderEvent =
  | ShippableOrderPlaced of ShippableOrderPlaced
  | BillableOrderPlaced of BillableOrderPlaced
  | AcknowledgmentSent of OrderAcknowledgmentSent
```
""",
        },
    ],
    'ch06.md': [
        {
            'first': '`type` `CustomerEmail =`',
            'last': '- `| Verified` **`of`** `EmailAddress`',
            'check': '| Verified of EmailAddress',
            'body': """
```fsharp
type CustomerEmail =
  | Unverified of EmailAddress
  | Verified of EmailAddress
```
""",
        },
        {
            'first': '`type` `CustomerEmail =`',
            'last': '- `| Verified` **`of`** `VerifiedEmailAddress` _`// different from normal EmailAddress`_',
            'check': 'VerifiedEmailAddress',
            'body': """
```fsharp
type CustomerEmail =
  | Unverified of EmailAddress
  | Verified of VerifiedEmailAddress  // different from normal EmailAddress
```
""",
        },
        {
            'single': True,
            'first': 'printfn "Success. Value is %A" uQty let innerValue = UnitQuantity.value uQty printfn "innerValue is %i" innerValue',
            'check': 'printfn "innerValue is %i" innerValue',
            'body': """
  printfn "Success. Value is %A" uQty
  let innerValue = UnitQuantity.value uQty
  printfn "innerValue is %i" innerValue
""",
        },
    ],
    'ch11.md': [
        {
            'single': True,
            'first': '- **`let`** `nameDtoFromDomain (name:Name) :NameDto =` **`let`** `first = name.First |> String50.value` **`let`** `last = name.Last |> String50.value {First=first; Last=last}`',
            'check': 'nameDtoFromDomain (name:Name) :NameDto =',
            'body': """
```fsharp
let nameDtoFromDomain (name:Name) :NameDto =
    let first = name.First |> String50.value
    let last = name.Last |> String50.value
    {First=first; Last=last}
```
""",
        },
    ],
    'ch07.md': [
        {
            'first': '- **`type`** `GetProductPrice = ProductCode -> Price`',
            'last': '',
            'single': True,
            'body': """
```fsharp
type GetProductPrice = ProductCode -> Price
```
""",
        },
        {
            'first': 'let addItem cart item =',
            'last': '// ignore cart',
            'check': 'ActiveCart {UnpaidItems = item :: existingItems}',
            'body': """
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
        },
        {
            'first': 'let makePayment cart payment =',
            'last': '| PaidCart _ -> // ignore cart',
            'check': 'PaidCart {PaidItems = existingItems; Payment=payment}',
            'body': """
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
        },
    ],
}

# 有角标但译文没给 URL 的，按英文原书页脚补上（编号 → URL）。
FOOTNOTE_BACKFILL = {
    'foreword.md': {
        1: 'https://pragprog.com/titles/swdddf/source_code',
    },
    'ch03.md': {
        2: 'https://www.martinfowler.com/bliki/MicroservicePremium.html',
        6: 'https://www.infoq.com/articles/consumer-driven-contracts',
    },
    'ch06.md': {
        1: 'https://fsprojects.github.io/FSharpx.Collections/',
        2: 'http://www.enterpriseintegrationpatterns.com/ramblings/18_starbucks.html',
    },
    'ch10.md': {
        1: 'https://fsharpforfunandprofit.com/posts/elevated-world-4/',
        2: 'https://fsharpforfunandprofit.com/posts/elevated-world-3/#validation',
    },
    'ch12.md': {
        1: 'http://microservices.io/patterns/data/event-sourcing.html',
        6: 'http://fsprojects.github.io/FSharp.Data.SqlClient/',
    },
    'ch13.md': {
        2: 'https://en.wikipedia.org/wiki/Buy_one,_get_one_free',
    },
}

# 被空格隔开、不紧贴前词的角标（正常角标紧贴非空白字符）。
SPACED_BADGES = {
    'ch03.md': [
        ('*消费者驱动契约* 6', '*消费者驱动契约*[^6]', 6),
    ],
    'ch13.md': [
        ('*活动模式* 1', '*活动模式*[^1]', 1),
    ],
}


# 语法高亮自检里跑的 node 探针脚本。
HLJS_PROBE = """
const fs = require("fs");
global.window = global;
global.document = { addEventListener: function () {}, querySelectorAll: function () { return []; } };
eval(fs.readFileSync(process.argv[1], "utf8"));
eval(fs.readFileSync(process.argv[2], "utf8"));
function run(code, lang) {
  const v = String(hljs.versionString || "");
  if (v.startsWith("11") || v.startsWith("12")) {
    return hljs.highlight(code, { language: lang }).value;
  }
  return hljs.highlight(lang, code).value;
}
const fsOut = run('let f x = if x > 0 then "pos" else 1', "fsharp");
if (fsOut.indexOf("hljs-keyword") < 0) {
  console.error("fsharp output has no hljs-keyword: " + fsOut);
  process.exit(1);
}
const sqlOut = run("select id from orders where id = 1", "sql");
if (sqlOut.indexOf("hljs-keyword") < 0) {
  console.error("sql output has no hljs-keyword: " + sqlOut);
  process.exit(1);
}
// mdBook 的 highlight.js 构建只导出 highlightBlock（没有 highlightAll），
// 我们的注入脚本必须走 highlightBlock；这里用桩 DOM 跑一遍注入脚本本身，
// 确认它真的会去重高亮 fsharp 代码块（写错 API 名会在这里暴露）。
if (typeof hljs.highlightBlock !== "function") {
  console.error("bundle has no hljs.highlightBlock");
  process.exit(1);
}
let handler = null;
let calls = 0;
const fakeEl = { className: "language-fsharp" };
global.document = {
  addEventListener: function (name, fn) { if (name === "DOMContentLoaded") handler = fn; },
  querySelectorAll: function () { return [fakeEl]; },
  createElement: function () { return {}; },
};
hljs.highlightBlock = function (el) { if (el === fakeEl) calls += 1; };
eval(fs.readFileSync(process.argv[2], "utf8"));
if (!handler) { console.error("injected script registers no DOMContentLoaded handler"); process.exit(1); }
handler();
if (calls !== 1) { console.error("injected script did not re-highlight the fsharp block"); process.exit(1); }
console.log("hljs " + hljs.versionString + ": fsharp-keyword=ok sql-keyword=ok rehighlight=ok");
"""
