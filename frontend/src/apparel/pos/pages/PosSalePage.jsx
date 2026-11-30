import React, { useState, useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { 
  Barcode, Search, ShoppingBag, Trash2, Plus, Minus, 
  CreditCard, Banknote, User, Settings, Clock, RotateCcw, 
  Tag, CheckCircle2, AlertCircle 
} from "lucide-react";
import ApparelVariantPicker from "../components/ApparelVariantPicker";
import { searchPosProducts, checkoutSale, fetchCurrentShift } from "../api/posClient";

export default function PosSalePage() {
  const [searchQuery, setSearchQuery] = useState("");
  const [products, setProducts] = useState([]);
  const [loadingSearch, setLoadingSearch] = useState(false);
  
  // المنتج المختار لعرض مقاساته وألوانه
  const [activeProduct, setActiveProduct] = useState(null);
  const [selectedVariant, setSelectedVariant] = useState(null);

  // السلة والحسابات
  const [cart, setCart] = useState([]);
  const [discountAmount, setDiscountAmount] = useState(0);
  const [notes, setNotes] = useState("");
  const [processingCheckout, setProcessingCheckout] = useState(false);
  const [checkoutSuccess, setCheckoutSuccess] = useState(null);
  const [checkoutError, setCheckoutError] = useState(null);

  // حالة الوردية
  const [shift, setShift] = useState(null);
  const searchInputRef = useRef(null);

  useEffect(() => {
    loadShift();
    handleSearch(""); // جلب أحدث المنتجات
  }, []);

  async function loadShift() {
    try {
      const data = await fetchCurrentShift();
      setShift(data);
    } catch {
      // الوردية قد تكون مغلقة
      setShift(null);
    }
  }

  async function handleSearch(q) {
    setLoadingSearch(true);
    try {
      const res = await searchPosProducts(q);
      setProducts(res?.items || res || []);
    } catch (e) {
      console.error("Search failed:", e);
    } finally {
      setLoadingSearch(false);
    }
  }

  function handleProductClick(product) {
    setActiveProduct(product);
    // إذا كان له مقاس واحد فقط نختاره تلقائياً
    if (product.variants?.length === 1) {
      addToCart(product, product.variants[0]);
    } else {
      setSelectedVariant(null);
    }
  }

  function addToCart(product, variant) {
    if (!product || !variant) return;

    setCart((prev) => {
      const existingIndex = prev.findIndex(
        (item) => item.variant_id === variant.id
      );

      if (existingIndex > -1) {
        const next = [...prev];
        next[existingIndex].quantity += 1;
        return next;
      }

      return [
        ...prev,
        {
          product_id: product.id,
          product_name: product.name,
          variant_id: variant.id,
          size: variant.size || "قياسي",
          color: variant.color || "قياسي",
          color_code: variant.color_code || null,
          price: Number(variant.price || product.base_price || 0),
          quantity: 1,
        },
      ];
    });

    setActiveProduct(null);
    setSelectedVariant(null);
    if (searchInputRef.current) {
      searchInputRef.current.focus();
    }
  }

  function updateQuantity(variantId, delta) {
    setCart((prev) =>
      prev
        .map((item) => {
          if (item.variant_id === variantId) {
            const nextQty = item.quantity + delta;
            return nextQty > 0 ? { ...item, quantity: nextQty } : null;
          }
          return item;
        })
        .filter(Boolean)
    );
  }

  function removeFromCart(variantId) {
    setCart((prev) => prev.filter((item) => item.variant_id !== variantId));
  }

  // الحسابات الإجمالية
  const subtotal = cart.reduce((sum, item) => sum + item.price * item.quantity, 0);
  const total = Math.max(0, subtotal - Number(discountAmount || 0));

  async function handleConfirmSale(method = "cash") {
    if (cart.length === 0) return;
    setProcessingCheckout(true);
    setCheckoutError(null);
    setCheckoutSuccess(null);

    try {
      const salePayload = {
        items: cart.map((item) => ({
          variant_id: item.variant_id,
          quantity: item.quantity,
          unit_price: item.price,
        })),
        payments: [
          {
            method,
            amount: total,
          },
        ],
        discount: Number(discountAmount || 0),
        notes,
      };

      const result = await checkoutSale(salePayload);
      setCheckoutSuccess(result);
      setCart([]);
      setDiscountAmount(0);
      setNotes("");
    } catch (err) {
      setCheckoutError(err?.message || "تعذر إتمام عملية البيع");
    } finally {
      setProcessingCheckout(false);
    }
  }

  return (
    <div className="flex flex-col h-[calc(100vh-4rem)] bg-background" dir="rtl">
      {/* شريط أدوات الكاشير العلوي */}
      <header className="flex items-center justify-between px-4 py-2.5 border-b bg-card shrink-0">
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2">
            <span className="p-1.5 bg-primary/10 text-primary rounded-lg">
              <ShoppingBag className="w-5 h-5" />
            </span>
            <h1 className="font-bold text-lg">كاشير الملابس (Apparel POS)</h1>
          </div>

          <div className="h-4 w-px bg-border mx-1" />

          {/* حالة الوردية */}
          <div className="flex items-center gap-1.5 text-xs text-muted-foreground bg-muted/40 px-2.5 py-1 rounded-full">
            <Clock className="w-3.5 h-3.5" />
            {shift ? (
              <span className="text-emerald-600 font-medium">وردية مفتوحة #{shift.id}</span>
            ) : (
              <span className="text-amber-600 font-medium">الوردية مغلقة</span>
            )}
          </div>
        </div>

        {/* روابط سريعة للورديات والإعدادات */}
        <div className="flex items-center gap-2">
          <Link
            to="/apparel/pos/returns"
            className="flex items-center gap-1 text-xs px-3 py-1.5 rounded-lg border hover:bg-accent transition"
          >
            <RotateCcw className="w-3.5 h-3.5 text-muted-foreground" />
            <span>المرتجعات والاستبدال</span>
          </Link>

          <Link
            to="/apparel/pos/shifts"
            className="flex items-center gap-1 text-xs px-3 py-1.5 rounded-lg border hover:bg-accent transition"
          >
            <Clock className="w-3.5 h-3.5 text-muted-foreground" />
            <span>الورديات والخزينة</span>
          </Link>

          <Link
            to="/apparel/pos/settings"
            className="flex items-center gap-1 text-xs px-3 py-1.5 rounded-lg border hover:bg-accent transition bg-muted/20"
          >
            <Settings className="w-3.5 h-3.5 text-primary" />
            <span className="font-medium text-foreground">إعدادات الكاشير</span>
          </Link>
        </div>
      </header>

      {/* المحتوى الرئيسي: مقسوم بين المنتجات والسلة */}
      <div className="flex-1 flex overflow-hidden">
        {/* الجانب الأيمن: المنتجات والبحث */}
        <div className="flex-1 flex flex-col p-4 border-l overflow-y-auto">
          {/* شريط البحث والباركود */}
          <div className="relative mb-4 shrink-0">
            <Search className="w-4 h-4 absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
            <input
              ref={searchInputRef}
              type="text"
              value={searchQuery}
              onChange={(e) => {
                setSearchQuery(e.target.value);
                handleSearch(e.target.value);
              }}
              placeholder="امسح الباركود أو ابحث عن قطعة الملابس بالاسم أو الكود..."
              className="w-full bg-card border rounded-xl pr-9 pl-12 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary shadow-sm"
            />
            <span className="absolute left-3 top-1/2 -translate-y-1/2 text-xs text-muted-foreground flex items-center gap-1">
              <Barcode className="w-4 h-4" />
              <span>ماسح الباركود جاهز</span>
            </span>
          </div>

          {/* نافذة اختيار المقاس واللون للمنتج النشط */}
          {activeProduct && activeProduct.variants?.length > 1 && (
            <div className="mb-4 bg-card border border-primary/30 rounded-xl p-3 shadow-md animate-in fade-in duration-200">
              <div className="flex justify-between items-center mb-2">
                <span className="text-sm font-bold">{activeProduct.name}</span>
                <button
                  onClick={() => setActiveProduct(null)}
                  className="text-xs text-muted-foreground hover:text-foreground"
                >
                  إلغاء
                </button>
              </div>
              <ApparelVariantPicker
                variants={activeProduct.variants}
                selectedVariant={selectedVariant}
                onSelectVariant={(v) => {
                  setSelectedVariant(v);
                  addToCart(activeProduct, v);
                }}
              />
            </div>
          )}

          {/* شبكة المنتجات المتاحة */}
          <div className="flex-1">
            <h3 className="text-xs font-semibold text-muted-foreground mb-2.5">
              قطع الملابس المتاحة ({products.length}):
            </h3>

            {loadingSearch ? (
              <div className="text-center py-12 text-sm text-muted-foreground">جاري البحث...</div>
            ) : products.length === 0 ? (
              <div className="text-center py-12 text-sm text-muted-foreground border-2 border-dashed rounded-xl">
                لا توجد قطع ملابس مطابقة للبحث
              </div>
            ) : (
              <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3">
                {products.map((p) => (
                  <button
                    key={p.id}
                    onClick={() => handleProductClick(p)}
                    className="flex flex-col text-right p-3 bg-card hover:bg-accent border rounded-xl transition shadow-sm hover:border-primary/50 group"
                  >
                    <div className="font-semibold text-sm line-clamp-2 mb-1 group-hover:text-primary">
                      {p.name}
                    </div>
                    <div className="text-xs text-muted-foreground mb-2">
                      {p.category_name || "ملابس"}
                    </div>
                    <div className="mt-auto flex justify-between items-center text-xs font-bold text-primary">
                      <span>{p.base_price || p.price || 0} ج.م</span>
                      <span className="text-[11px] font-normal text-muted-foreground bg-muted px-1.5 py-0.5 rounded">
                        {p.variants?.length || 1} مقاسات
                      </span>
                    </div>
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* الجانب الأيسر: سلة الفاتورة الحالية والحسابات */}
        <div className="w-96 bg-card flex flex-col justify-between shrink-0 shadow-lg">
          {/* رأس السلة */}
          <div className="p-4 border-b flex justify-between items-center bg-muted/10">
            <div className="flex items-center gap-2">
              <ShoppingBag className="w-4 h-4 text-primary" />
              <h2 className="font-bold text-sm">فاتورة البيع الحالية</h2>
            </div>
            {cart.length > 0 && (
              <button
                onClick={() => setCart([])}
                className="text-xs text-destructive hover:underline flex items-center gap-1"
              >
                <Trash2 className="w-3 h-3" />
                <span>إفراغ</span>
              </button>
            )}
          </div>

          {/* قائمة عناصر السلة */}
          <div className="flex-1 overflow-y-auto p-3 space-y-2.5">
            {checkoutSuccess && (
              <div className="p-3 bg-emerald-500/10 border border-emerald-500/20 text-emerald-700 dark:text-emerald-300 rounded-lg text-xs flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 shrink-0" />
                <span>تم إتمام الفاتورة بنجاح رقم #{checkoutSuccess.invoice_id || checkoutSuccess.id}!</span>
              </div>
            )}

            {checkoutError && (
              <div className="p-3 bg-destructive/10 border border-destructive/20 text-destructive rounded-lg text-xs flex items-center gap-2">
                <AlertCircle className="w-4 h-4 shrink-0" />
                <span>{checkoutError}</span>
              </div>
            )}

            {cart.length === 0 ? (
              <div className="h-full flex flex-col items-center justify-center text-muted-foreground text-xs py-16 gap-2">
                <ShoppingBag className="w-8 h-8 opacity-20" />
                <span>السلة فارغة، اختر قطع الملابس للبدء</span>
              </div>
            ) : (
              cart.map((item) => (
                <div
                  key={item.variant_id}
                  className="flex items-center justify-between p-2.5 bg-background border rounded-lg text-xs"
                >
                  <div className="flex-1 pr-1">
                    <div className="font-semibold">{item.product_name}</div>
                    <div className="text-[11px] text-muted-foreground flex items-center gap-1 mt-0.5">
                      <span className="font-medium text-foreground">المقاس: {item.size}</span>
                      <span>•</span>
                      <span>اللون: {item.color}</span>
                    </div>
                    <div className="text-primary font-bold mt-1">
                      {item.price} ج.م × {item.quantity} = {item.price * item.quantity} ج.م
                    </div>
                  </div>

                  {/* أزرار زيادة ونقصان الكمية */}
                  <div className="flex items-center gap-1 bg-muted/40 p-1 rounded-md">
                    <button
                      onClick={() => updateQuantity(item.variant_id, 1)}
                      className="p-1 hover:bg-background rounded"
                    >
                      <Plus className="w-3 h-3" />
                    </button>
                    <span className="w-5 text-center font-bold">{item.quantity}</span>
                    <button
                      onClick={() => updateQuantity(item.variant_id, -1)}
                      className="p-1 hover:bg-background rounded"
                    >
                      <Minus className="w-3 h-3" />
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>

          {/* ملخص الحساب والإتمام */}
          <div className="p-4 border-t bg-muted/10 space-y-3 shrink-0">
            <div className="space-y-1.5 text-xs">
              <div className="flex justify-between text-muted-foreground">
                <span>المجموع الفرعي:</span>
                <span>{subtotal.toFixed(2)} ج.م</span>
              </div>

              <div className="flex justify-between items-center text-muted-foreground">
                <span className="flex items-center gap-1">
                  <Tag className="w-3 h-3" />
                  <span>خصم يدوي:</span>
                </span>
                <input
                  type="number"
                  min="0"
                  max={subtotal}
                  value={discountAmount}
                  onChange={(e) => setDiscountAmount(e.target.value)}
                  className="w-20 text-left border rounded px-1.5 py-0.5 text-xs bg-background"
                />
              </div>

              <div className="flex justify-between text-base font-extrabold text-foreground pt-1 border-t">
                <span>الإجمالي الصافي:</span>
                <span className="text-primary">{total.toFixed(2)} ج.م</span>
              </div>
            </div>

            {/* أزرار الدفع السريع */}
            <div className="grid grid-cols-2 gap-2 pt-1">
              <button
                onClick={() => handleConfirmSale("cash")}
                disabled={cart.length === 0 || processingCheckout}
                className="flex items-center justify-center gap-1.5 bg-emerald-600 hover:bg-emerald-700 text-white font-bold py-2.5 rounded-lg text-xs shadow disabled:opacity-50 transition"
              >
                <Banknote className="w-4 h-4" />
                <span>دفع كاش (نقدي)</span>
              </button>

              <button
                onClick={() => handleConfirmSale("card")}
                disabled={cart.length === 0 || processingCheckout}
                className="flex items-center justify-center gap-1.5 bg-primary hover:bg-primary/90 text-primary-foreground font-bold py-2.5 rounded-lg text-xs shadow disabled:opacity-50 transition"
              >
                <CreditCard className="w-4 h-4" />
                <span>دفع شبكة / فيزا</span>
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
