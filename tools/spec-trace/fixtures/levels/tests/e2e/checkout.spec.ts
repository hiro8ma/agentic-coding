import { expect, test } from "@playwright/test";

test("REQ-2 在庫のない商品はカートに入れられない", async ({ page }) => {
  await page.goto("/products/sold-out");
  await expect(page.getByRole("button", { name: "カートに入れる" })).toBeDisabled();
});
