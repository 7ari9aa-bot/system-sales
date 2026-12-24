import { Input } from "@/cashier/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import FormField from "@/cashier/components/products/FormField";
import { DOT, GRID2, INPUT, SECTION, SECTION_HEAD, SECTION_TITLE, SELECT_TRIGGER } from "@/cashier/components/products/formStyles";
import NamedPicker from "@/cashier/components/products/NamedPicker";
import SeasonPicker from "@/cashier/components/products/SeasonPicker";
import { useBrands, useCategories, useCreateBrand, useCreateCategory } from "@/cashier/api/useCatalogWrite";
import { useShopOptions } from "@/cashier/api/useShopOptions";
import { resolveSizePreset, sizePresetChoices } from "@/cashier/lib/shopOptions";
import { useOptionalT } from "@/lib/i18n";

// بيانات الموديل الأساسية: الاسم، الفئة، العلامة، الموسم، نظام المقاسات، والجنس،
// والخامة والوصف الاختياريين (بيوصلوا للكتالوج والبحث والمتجر؛ كانوا في قاعدة البيانات من غير إدخال).
export default function ProductBasicsSection({ form, onPatch, sizePreset, onSizePresetChange }) {
  const t = useOptionalT();
  const { options } = useShopOptions();
  const sizeChoices = sizePresetChoices(options.sizeSets);
  const categories = useCategories();
  const brands = useBrands();
  const createCategory = useCreateCategory();
  const createBrand = useCreateBrand();

  return (
    <div className={SECTION}>
      <div className={SECTION_HEAD}>
        <span className={DOT} />
        <h2 className={SECTION_TITLE}>البيانات الأساسية</h2>
      </div>

      <div className={GRID2}>
        <FormField label="اسم الموديل">
          <Input
            value={form.name}
            onChange={(e) => onPatch({ name: e.target.value })}
            placeholder="مثال: فستان ورد"
            aria-label="اسم الموديل"
            className={INPUT}
          />
        </FormField>

        <FormField label="الفئة">
          <NamedPicker
            items={categories.data ?? []}
            loading={categories.isLoading}
            value={form.categoryId}
            onChange={(id) => onPatch({ categoryId: id })}
            onCreate={(name) => createCategory.mutateAsync(name)}
            noneLabel="بدون فئة"
            addLabel="+ فئة جديدة"
            placeholder="اسم الفئة"
          />
        </FormField>

        <FormField label="العلامة التجارية">
          <NamedPicker
            items={brands.data ?? []}
            loading={brands.isLoading}
            value={form.brandId}
            onChange={(id) => onPatch({ brandId: id })}
            onCreate={(name) => createBrand.mutateAsync(name)}
            noneLabel="بدون علامة"
            addLabel="+ علامة جديدة"
            placeholder="اسم العلامة"
          />
        </FormField>

        <FormField label="الموسم">
          <SeasonPicker
            value={form.season ?? ""}
            onChange={(val) => onPatch({ season: val })}
            placeholder="اختر الموسم"
            noneLabel="بدون موسم"
          />
        </FormField>

        <FormField label="نظام المقاسات">
          <Select value={resolveSizePreset(options.sizeSets, sizePreset)} onValueChange={onSizePresetChange}>
            <SelectTrigger className={SELECT_TRIGGER} aria-label="نظام المقاسات">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {sizeChoices.map((p) => (
                <SelectItem key={p.key} value={p.key}>
                  {p.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </FormField>

        <FormField label={t("products.material", "الخامة")}>
          <Input
            value={form.material ?? ""}
            onChange={(e) => onPatch({ material: e.target.value })}
            placeholder={t("products.materialPlaceholder", "مثال: قطن، كتان، جينز (اختياري)")}
            aria-label={t("products.material", "الخامة")}
            maxLength={60}
            className={INPUT}
          />
        </FormField>

        <FormField label="الجنس">
          <Select
            value={form.targetGender || "all"}
            onValueChange={(val) => onPatch({ targetGender: val === "all" ? "" : val })}
          >
            <SelectTrigger className={SELECT_TRIGGER} aria-label="الجنس">
              <SelectValue placeholder="اختر الجنس" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">للجنسين (Unisex)</SelectItem>
              <SelectItem value="men">رجالي</SelectItem>
              <SelectItem value="women">نسائي</SelectItem>
              <SelectItem value="kids">أطفال</SelectItem>
              <SelectItem value="boys">أولادي</SelectItem>
              <SelectItem value="girls">بناتي</SelectItem>
            </SelectContent>
          </Select>
        </FormField>
      </div>

      <div className="mt-3">
        <FormField label={t("products.description", "وصف المنتج")}>
          <textarea
            value={form.description ?? ""}
            onChange={(e) => onPatch({ description: e.target.value })}
            placeholder={t("products.descriptionPlaceholder", "وصف اختياري يظهر للعملاء ويساعد في البحث")}
            aria-label={t("products.description", "وصف المنتج")}
            rows={3}
            className="w-full resize-y rounded-xl border border-border bg-background px-3 py-2 text-[13px] leading-6 outline-none focus:ring-2 focus:ring-primary/30"
          />
        </FormField>
      </div>
    </div>
  );
}
