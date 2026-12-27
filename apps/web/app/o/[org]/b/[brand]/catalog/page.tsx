import { CurrencyPicker, Badge, Card, EmptyState, Field, InlineAlert, Input, PageHeader, Select, Textarea } from "@mos/ui";

import { MoreFields } from "@/components/more-fields";

import { ActionForm } from "@/components/action-form";
import { CsvFileField } from "@/components/csv-file-field";
import { can, rightsIn } from "@/lib/roles";
import { api, data } from "@/lib/api";
import { defaultCurrency } from "@/lib/preferences-server";
import { formatMinor, minorToDecimal } from "@/lib/money";
import { human } from "@/lib/objectives";
import { marginReason } from "@/lib/products";
import { doneNotice } from "@/lib/done-notice";

import { createProduct, importProducts, setProductStatus, updateProduct } from "./actions";

const AVAILABILITY_TONE = {
  in_stock: "success",
  limited: "warning",
  out_of_stock: "danger",
  preorder: "info",
  discontinued: "neutral",
  not_applicable: "neutral",
} as const;

const DONE = {
  archived: "Product archived. It is under Archived below, where you can restore it.",
  restored: "Product restored to your list.",
};

export default async function Catalog({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ done?: string | string[] }>;
}) {
  const { org, brand } = await params;
  const done = doneNotice((await searchParams).done, DONE);
  const client = await api(`/o/${org}/b/${brand}/catalog`);
  const [products, me] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/products", { params: { path: { org_id: org, brand_id: brand } } })
      .then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
  ]);
  const canWrite = can(rightsIn(me, org), "catalog.write");
  const currency = await defaultCurrency(client, org);
  const active = products.filter((p) => p.status === "active");
  const archived = products.filter((p) => p.status !== "active");
  return (
    <>
      <PageHeader
        title="Products"
        description="What you sell, with prices and costs. Profit is worked out, never guessed: a missing cost shows as not available, not zero."
      />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        {/* min-w-0: lets the wide table scroll inside its card instead of widening the page. */}
        <div className="flex min-w-0 flex-col gap-6">
          {done ? <InlineAlert tone="success" title={done} /> : null}
          <Card className="overflow-x-auto p-0">
            {active.length === 0 ? (
              <div className="p-5">
                <EmptyState title="No products yet">Add them one by one, or import a spreadsheet (CSV).</EmptyState>
              </div>
            ) : (
              <table className="w-full text-sm">
                <thead className="border-b border-border text-left text-[0.8125rem] text-fg-muted">
                  <tr>
                    <th className="px-4 py-2 font-medium">Product</th>
                    <th className="px-4 py-2 text-right font-medium">Price</th>
                    <th className="px-4 py-2 text-right font-medium">Your cost</th>
                    <th className="px-4 py-2 text-right font-medium" title="Gross margin: price minus your cost, as a share of the price">
                      Profit on each sale
                    </th>
                    <th className="px-4 py-2 font-medium">Availability</th>
                    <th className="px-4 py-2 font-medium" />
                  </tr>
                </thead>
                {/* One group of rows per product: its figures, then its Edit form across the whole
                    width, so the form never makes the table wider than its card. */}
                {active.map((p) => (
                  <tbody key={p.id} className="border-b border-border last:border-b-0">
                    <tr>
                      <td className="px-4 py-2">
                        <p className="font-medium wrap-anywhere">{p.name}</p>
                        <p className="text-[0.75rem] text-fg-muted">
                          {p.sku}
                          {p.category ? ` · ${p.category}` : ""}
                        </p>
                      </td>
                      <td className="px-4 py-2 text-right tabular-nums">
                        {p.price_minor === null ? <span className="text-fg-muted">Not set</span> : formatMinor(p.price_minor, p.currency)}
                      </td>
                      <td className="px-4 py-2 text-right tabular-nums">
                        {p.unit_cost_minor === null ? <span className="text-fg-muted">Not set</span> : formatMinor(p.unit_cost_minor, p.currency)}
                      </td>
                      <td className="px-4 py-2 text-right tabular-nums">
                        {p.gross_margin?.status === "ok" ? (
                          `${p.gross_margin.value_pct}%`
                        ) : (
                          <span className="text-[0.75rem] text-fg-muted" title="Worked out only when the price and your cost are known">
                            Not available{p.gross_margin?.reason ? `: ${marginReason(p.gross_margin.reason)}` : ""}
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-2">
                        <Badge tone={AVAILABILITY_TONE[p.availability as keyof typeof AVAILABILITY_TONE] ?? "neutral"}>
                          {human(p.availability)}
                        </Badge>
                      </td>
                      <td className="px-4 py-2 text-right">
                        {canWrite ? (
                          <ActionForm
                            action={setProductStatus.bind(null, org, brand, p.id, "archived")}
                            submitLabel="Archive"
                            variant="secondary"
                            className="flex justify-end"
                          />
                        ) : null}
                      </td>
                    </tr>
                    {canWrite ? (
                      <tr>
                        <td colSpan={6} className="px-4 pb-3">
                        <MoreFields label={`Edit ${p.name}`}>
                          <ActionForm
                            action={updateProduct.bind(null, org, brand, p.id, p.currency)}
                            submitLabel="Save changes"
                            pendingLabel="Saving…"
                          >
                            <Field id={`name-${p.id}`} label="Name">
                              <Input id={`name-${p.id}`} name="name" defaultValue={p.name} required maxLength={300} />
                            </Field>
                            <Field id={`category-${p.id}`} label="Category (optional)">
                              <Input id={`category-${p.id}`} name="category" defaultValue={p.category ?? ""} maxLength={200} />
                            </Field>
                            <Field id={`price-${p.id}`} label={`Price (${p.currency})`}>
                              <Input
                                id={`price-${p.id}`}
                                name="price"
                                inputMode="decimal"
                                defaultValue={p.price_minor === null ? "" : minorToDecimal(p.price_minor, p.currency)}
                              />
                            </Field>
                            <Field id={`unit_cost-${p.id}`} label={`Your cost (${p.currency})`}>
                              <Input
                                id={`unit_cost-${p.id}`}
                                name="unit_cost"
                                inputMode="decimal"
                                defaultValue={p.unit_cost_minor === null ? "" : minorToDecimal(p.unit_cost_minor, p.currency)}
                              />
                            </Field>
                            <Field id={`availability-${p.id}`} label="Availability">
                              <Select id={`availability-${p.id}`} name="availability" defaultValue={p.availability}>
                                {Object.keys(AVAILABILITY_TONE).map((a) => (
                                  <option key={a} value={a}>
                                    {human(a)}
                                  </option>
                                ))}
                              </Select>
                            </Field>
                          </ActionForm>
                        </MoreFields>
                        </td>
                      </tr>
                    ) : null}
                  </tbody>
                ))}
              </table>
            )}
          </Card>
          {archived.length > 0 ? (
            <Card>
              <h2 className="mb-3 font-medium">Archived</h2>
              <ul className="flex flex-col gap-2 text-sm">
                {archived.map((p) => (
                  <li key={p.id} className="flex items-center justify-between gap-3">
                    <span>
                      {p.name} <span className="text-fg-muted">({p.sku})</span>
                    </span>
                    {canWrite ? (
                      <ActionForm action={setProductStatus.bind(null, org, brand, p.id, "active")} submitLabel="Restore" variant="secondary" className="flex" />
                    ) : null}
                  </li>
                ))}
              </ul>
            </Card>
          ) : null}
        </div>
        {canWrite ? (
        <div className="flex flex-col gap-6">
          <Card role="region" aria-labelledby="add-product">
            <h2 id="add-product" className="mb-4 font-medium">
              Add a product
            </h2>
            <ActionForm action={createProduct.bind(null, org, brand)} submitLabel="Add product" resetOnSuccess>
              <Field id="sku" label="Product code (SKU)" hint="Your own short code for it, e.g. DEL-GOA.">
                <Input id="sku" name="sku" required maxLength={100} />
              </Field>
              <Field id="name" label="Name">
                <Input id="name" name="name" required maxLength={300} />
              </Field>
              <Field id="category" label="Category (optional)">
                <Input id="category" name="category" maxLength={200} />
              </Field>
              {/* The side card is 22rem: Currency gets its own row, Price and Your cost share the next. */}
              <div className="grid grid-cols-2 items-start gap-3">
                <div className="col-span-2">
                  <Field id="currency" label="Currency">
                    <CurrencyPicker id="currency" name="currency" defaultValue={currency} />
                  </Field>
                </div>
                <Field id="price" label="Price">
                  <Input id="price" name="price" inputMode="decimal" placeholder="1299.00" />
                </Field>
                <Field id="unit_cost" label="Your cost">
                  <Input id="unit_cost" name="unit_cost" inputMode="decimal" />
                </Field>
              </div>
              <Field id="availability" label="Availability">
                <Select id="availability" name="availability" defaultValue="not_applicable">
                  {Object.keys(AVAILABILITY_TONE).map((a) => (
                    <option key={a} value={a}>
                      {human(a)}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field id="description" label="Description (optional)">
                <Textarea id="description" name="description" rows={2} maxLength={20000} />
              </Field>
            </ActionForm>
          </Card>
          <Card>
            <h2 className="mb-1 font-medium">Import a spreadsheet</h2>
            <p className="mb-4 text-[0.8125rem] text-fg-muted">
              Save the sheet as CSV with these column names: sku, name, currency, and if you have them category, description,
              price, unit_cost, availability. Rows with a product code already here are updated. Any error rejects the whole file.
            </p>
            <ActionForm action={importProducts.bind(null, org, brand)} submitLabel="Import" variant="secondary" resetOnSuccess>
              <CsvFileField id="csv" label="CSV file" required className="py-1.5" />
            </ActionForm>
          </Card>
        </div>
        ) : null}
      </div>
    </>
  );
}
