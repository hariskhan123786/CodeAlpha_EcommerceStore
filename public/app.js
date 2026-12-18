const $ = (id) => document.getElementById(id);
const money = (n) => 'Rs ' + Number(n || 0).toLocaleString('en-PK');
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const IMG = {headphones:'/assets/headphones.jpg',watch:'/assets/watch.jpg',keyboard:'/assets/keyboard.jpg',backpack:'/assets/backpack.jpg',lamp:'/assets/lamp.jpg',earbuds:'/assets/earbuds.jpg',mouse:'/assets/mouse.jpg',bottle:'/assets/bottle.jpg',speaker:'/assets/speaker.jpg',camera:'/assets/camera.jpg',chair:'/assets/chair.jpg',hub:'/assets/hub.jpg'};
const imgOf = (p) => p.image_url || (p.image_path ? '/' + p.image_path.replace(/^\//,'') : IMG[p.icon]) || '/assets/hero.jpg';
const FALLBACK = {headphones:'photo-1505740420928-5e560c06d30e',watch:'photo-1523275335684-37898b6baf30',keyboard:'photo-1587829741301-dc798b83add3',backpack:'photo-1553062407-98eeb64c6a62',lamp:'photo-1507473885765-e6ed057f782c',earbuds:'photo-1590658268037-6bf12165a8df',mouse:'photo-1527864550417-7fd91fc51a46',bottle:'photo-1602143407151-7111542de6e8',speaker:'photo-1608043152269-423dbba4e7e1',camera:'photo-1520390138845-fd2d229dd553',chair:'photo-1592078615290-033ee584e267',hub:'photo-1588508065123-287b28e013da'};
const fb = (p) => `onerror="this.onerror=null;this.src='https://images.unsplash.com/${FALLBACK[p.icon] || 'photo-1484704849700-f032a568e944'}?w=900&q=80&auto=format&fit=crop'"`;
let allProducts = [], products = [], activeCategory = 'All', categoryList = ['All'];
let cart = JSON.parse(localStorage.getItem('velora_cart') || '[]');
let user = JSON.parse(localStorage.getItem('velora_user') || 'null');
let token = localStorage.getItem('velora_token') || '';
let authMode = 'login', detailQty = 1, detailProduct = null, searchTimer = null;
let storeConfig = { payment_methods: [{id:'Cash on Delivery',label:'Cash on Delivery',note:'Pay in cash when your order arrives.'}], whatsapp_number: null };
let appliedCoupon = null; // {code, discount}
let checkoutKey = null;
let wishlistIds = new Set(JSON.parse(localStorage.getItem('velora_wishlist') || '[]'));

function ratingHtml(p) {
  if (p.review_count > 0) return `<span class="rating">&#9733; ${p.rating} <span class="muted">(${p.review_count} verified review${p.review_count===1?'':'s'})</span></span>`;
  return `<span class="new-badge">New</span> <span class="muted" style="font-size:13px;font-weight:600">No reviews yet</span>`;
}
function visual(p) {
  const wished = wishlistIds.has(p.id);
  return `<div class="visual"><img src="${esc(imgOf(p))}" ${fb(p)} alt="${esc(p.name)}" loading="lazy" onclick="openProduct(${p.id})">
    <span class="cat-tag">${esc(p.category)}</span>
    <button class="wish-btn ${wished?'on':''}" aria-label="Save to wishlist" onclick="toggleWishlist(${p.id},event)">${wished?'♥':'♡'}</button>
    ${p.compare_at_price && p.compare_at_price > p.price ? `<span class="sale-tag">Sale</span>` : ''}
    ${p.stock <= 10 && p.stock > 0 ? `<span class="stock-tag">Only ${p.stock} left</span>` : ''}
    ${p.stock === 0 ? `<span class="stock-tag">Sold out</span>` : ''}</div>`;
}
function toast(msg) { const t = $('toast'); t.textContent = msg; t.classList.remove('hidden'); clearTimeout(t._h); t._h = setTimeout(() => t.classList.add('hidden'), 2600); }
async function api(path, options = {}) {
  const res = await fetch(path, { ...options, headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: 'Bearer ' + token } : {}), ...(options.headers || {}) } });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || 'Something went wrong.');
  return data;
}
const VIEWS = ['shop','detail','checkout','orders','success','wishlist','trust'];
function showView(name) {
  for (const v of VIEWS) { const el = $('view-' + v); if (el) el.classList.toggle('hidden', v !== name); }
  window.scrollTo({ top: 0, behavior: 'smooth' });
  if (name === 'orders') loadOrders();
  if (name === 'checkout') renderCheckout();
  if (name === 'wishlist') renderWishlist();
}
function goShop() { history.pushState({}, '', '/'); showView('shop'); }
function goSection(id) {
  if (location.pathname !== '/') history.pushState({}, '', '/');
  showView('shop');
  setTimeout(() => { const el = $(id); if (el) el.scrollIntoView({ behavior: 'smooth' }); }, 60);
}
function accountTap() { if (user) showView('orders'); else openAuth('login'); }
function focusSearch() { goSection('collection'); setTimeout(() => $('search').focus(), 650); }
function debouncedLoad() { clearTimeout(searchTimer); searchTimer = setTimeout(loadProducts, 220); }
function clearPriceFilter() { $('minPrice').value=''; $('maxPrice').value=''; loadProducts(); }

const CAT_IMG = {Audio:'/assets/cat-audio.jpg',Wearables:'/assets/cat-wearables.jpg',Home:'/assets/cat-home.jpg',Accessories:'/assets/cat-workspace.jpg',Bags:'/assets/backpack.jpg',Gaming:'/assets/mouse.jpg',Cameras:'/assets/camera.jpg',Furniture:'/assets/chair.jpg'};
function renderCategoryTiles(categories) {
  $('catGrid').innerHTML = categories.map(c =>
    `<button class="cat-tile reveal" onclick="setCategoryByName('${esc(c)}')"><img src="${CAT_IMG[c] || '/assets/hero.jpg'}" alt="${esc(c)}" loading="lazy"><span class="cat-info"><strong>${esc(c)}</strong><small>Shop ${esc(c)}</small></span></button>`).join('');
  observeReveals();
}
function setCategoryByName(c) { setCategory(c, true); }

async function loadProducts() {
  $('productGrid').innerHTML = '<div class="skeleton"></div>'.repeat(4);
  const q = new URLSearchParams({ search: $('search').value, category: activeCategory, sort: $('sort').value });
  if ($('minPrice').value) q.set('min_price', $('minPrice').value);
  if ($('maxPrice').value) q.set('max_price', $('maxPrice').value);
  try {
    const data = await api('/api/products?' + q);
    products = data.products;
    if (activeCategory === 'All' && !$('search').value && !$('minPrice').value && !$('maxPrice').value) {
      allProducts = products; renderStage();
      $('heroCount').textContent = products.length;
      renderCategoryTiles(data.categories);
    }
    categoryList = ['All', ...data.categories];
    $('categoriesBar').innerHTML = categoryList.map((c, i) =>
      `<button class="chip ${c === activeCategory ? 'active' : ''}" onclick="setCategoryByIndex(${i})">${esc(c)}</button>`).join('');
    $('resultCount').textContent = products.length === 1 ? 'Showing 1 piece' : `Showing ${products.length} pieces`;
    $('productGrid').innerHTML = products.map((p, i) => cardHtml(p, i)).join('');
    $('emptyMsg').classList.toggle('hidden', products.length > 0);
    observeReveals();
  } catch (err) { $('productGrid').innerHTML = `<p class="error">${esc(err.message)}</p>`; }
}
function setCategory(c, scroll) { activeCategory = c; loadProducts(); if (scroll) goSection('collection'); }
function setCategoryByIndex(i) { setCategory(categoryList[i] || 'All'); }
function priceHtml(p) {
  return `<span class="price">${money(p.price)}</span>` +
    (p.compare_at_price && p.compare_at_price > p.price ? ` <span class="compare-price">${money(p.compare_at_price)}</span>` : '');
}
function cardHtml(p, i = 0) {
  const dir = i % 3 === 0 ? 'reveal-l' : i % 3 === 2 ? 'reveal-r' : 'reveal-c';
  return `<article class="product ${dir}">${visual(p)}<div class="product-body">
    <h3 onclick="openProduct(${p.id})">${esc(p.name)}</h3>
    <p>${ratingHtml(p)} <span class="muted" style="font-size:13px">· ${p.stock} in stock</span></p>
    <p class="desc">${esc(p.description)}</p>
    <div class="price-row"><span>${priceHtml(p)}</span>
    <button class="add-btn" onclick="addToCart(${p.id},1)" ${p.stock === 0 ? 'disabled' : ''}>Add to Cart</button></div>
  </div></article>`;
}

async function openProduct(id, push = true) {
  try {
    const { product, related, reviews, can_review } = await api('/api/products/' + id);
    detailProduct = product; detailQty = 1;
    if (push) history.pushState({ product: id }, '', '/product/' + id);
    document.title = product.name + ' — VELORA';
    const gallery = [imgOf(product), ...(product.images || []).filter(u => u !== imgOf(product))];
    const eta = (d) => new Date(Date.now() + d * 864e5).toLocaleDateString('en-PK', { weekday:'short', day:'numeric', month:'short' });
    const shareUrl = location.origin + '/product/' + product.id;
    const waShare = 'https://wa.me/?text=' + encodeURIComponent(`${product.name} — ${money(product.price)} at VELORA: ${shareUrl}`);
    $('detailContent').innerHTML = `<div class="detail">
      <div>
        <div class="detail-visual"><img id="detailImg" src="${esc(gallery[0])}" ${fb(product)} alt="${esc(product.name)}"></div>
        ${gallery.length > 1 ? `<div class="thumbs">${gallery.map((u,i)=>`<button onclick="document.getElementById('detailImg').src='${esc(u)}'"><img src="${esc(u)}" alt="View ${i+1}"></button>`).join('')}</div>` : ''}
      </div>
      <div>
      <p class="eyebrow">${esc(product.category.toUpperCase())}</p>
      <h1>${esc(product.name)}</h1>
      <p>${ratingHtml(product)} <span class="muted">· ${product.stock} in stock</span></p>
      <p class="desc" style="margin:18px 0;font-size:16.5px">${esc(product.description)}</p>
      ${product.specs ? `<div class="specs"><h4>Specifications</h4><p>${esc(product.specs).replace(/\n/g,'<br>')}</p></div>` : ''}
      <p>${priceHtml(product)}</p>
      <div><span class="qty"><button onclick="changeQty(-1)" aria-label="Decrease">−</button><strong id="detailQty">1</strong><button onclick="changeQty(1)" aria-label="Increase">+</button></span>
      <button class="btn-dark" style="padding:16px 32px" onclick="addToCart(${product.id}, detailQty); toggleCart(true)" ${product.stock === 0 ? 'disabled' : ''}>${product.stock===0?'Sold Out':'Add to Cart'}</button>
      <button class="chip" style="margin-left:8px" onclick="toggleWishlist(${product.id},event)">${wishlistIds.has(product.id)?'♥ Saved':'♡ Wishlist'}</button></div>
      <div class="detail-meta">
        <p><strong>Delivery estimate:</strong> ${eta(2)} – ${eta(5)} · Free over Rs 5,000, otherwise flat Rs 250</p>
        <p><strong>Payment:</strong> Cash on Delivery available across Pakistan</p>
        <p><strong>Returns:</strong> 7-day easy exchange for damaged or wrong items — see <button class="link-btn" onclick="showTrust('returns')">Returns &amp; Exchange</button></p>
        <p><strong>Share:</strong> <a class="link-btn" target="_blank" rel="noopener" href="${waShare}">WhatsApp</a> · <button class="link-btn" onclick="copyLink('${shareUrl}')">Copy link</button></p>
      </div>
      </div></div>
      <div class="reviews-block">
        <h2 style="font-size:32px;margin-bottom:16px">Verified <em>reviews</em></h2>
        ${reviews.length ? reviews.map(r => `<div class="review-card">
            <p class="rating">${'★'.repeat(r.rating)}${'☆'.repeat(5-r.rating)} <span class="muted">· ${esc(r.reviewer)} · Verified purchase · ${fmtDate(r.created_at)}</span></p>
            ${r.title ? `<strong>${esc(r.title)}</strong>` : ''}<p class="muted" style="line-height:1.6">${esc(r.body)}</p></div>`).join('')
          : '<p class="muted">No reviews yet. Reviews here come only from customers whose order was delivered.</p>'}
        ${can_review ? `<form class="card form" style="margin-top:20px" onsubmit="submitReview(event,${product.id})">
            <h3 style="font-size:22px">Review this product</h3>
            <label>Rating (1–5)<select id="rev-rating"><option>5</option><option>4</option><option>3</option><option>2</option><option>1</option></select></label>
            <label>Title<input id="rev-title" placeholder="Short summary"></label>
            <label>Your review<textarea id="rev-body" rows="3" placeholder="How was it?"></textarea></label>
            <p class="error" id="revError"></p>
            <button class="btn-dark" type="submit">Submit Verified Review</button></form>`
          : `<p class="muted" style="margin-top:14px">${user ? 'You can review this product after your order for it is delivered.' : 'Log in with an account that has a delivered order to write a verified review.'}</p>`}
      </div>`;
    $('relatedGrid').innerHTML = related.map((p, i) => cardHtml(p, i)).join('') || '<p class="muted">No related products.</p>';
    observeReveals();
    showView('detail');
  } catch (err) { toast(err.message); }
}
function copyLink(url) {
  if (navigator.clipboard) navigator.clipboard.writeText(url).then(() => toast('Product link copied'));
  else toast(url);
}
async function submitReview(e, productId) {
  e.preventDefault();
  try {
    await api(`/api/products/${productId}/reviews`, { method:'POST', body: JSON.stringify({
      rating: Number($('rev-rating').value), title: $('rev-title').value, body: $('rev-body').value })});
    toast('Thank you — review published');
    allProducts = []; openProduct(productId, false); loadProducts();
  } catch (err) { $('revError').textContent = err.message; }
}
function backFromDetail() { if (history.length > 1) history.back(); else goShop(); }
function changeQty(d) {
  detailQty = Math.max(1, Math.min(detailProduct.stock || 1, detailQty + d));
  $('detailQty').textContent = detailQty;
}
window.addEventListener('popstate', () => {
  const m = location.pathname.match(/^\/product\/(\d+)$/);
  if (m) openProduct(Number(m[1]), false);
  else if (['/returns','/privacy','/terms'].includes(location.pathname)) showTrust(location.pathname.slice(1), false);
  else if (location.pathname === '/wishlist') showView('wishlist');
  else { document.title = 'VELORA — Curated Living & Tech'; showView('shop'); }
});

/* ---------- wishlist ---------- */
async function toggleWishlist(id, ev) {
  if (ev) ev.stopPropagation();
  if (user) {
    try {
      const data = await api('/api/wishlist/' + id, { method:'POST' });
      data.wished ? wishlistIds.add(id) : wishlistIds.delete(id);
      toast(data.wished ? 'Saved to wishlist' : 'Removed from wishlist');
    } catch (err) { toast(err.message); return; }
  } else {
    wishlistIds.has(id) ? wishlistIds.delete(id) : wishlistIds.add(id);
    localStorage.setItem('velora_wishlist', JSON.stringify([...wishlistIds]));
    toast(wishlistIds.has(id) ? 'Saved to wishlist' : 'Removed from wishlist');
  }
  loadProducts();
  if (!$('view-wishlist').classList.contains('hidden')) renderWishlist();
  if (detailProduct && !$('view-detail').classList.contains('hidden')) openProduct(detailProduct.id, false);
}
async function renderWishlist() {
  let items = [];
  if (user) {
    try { const data = await api('/api/wishlist'); items = data.products; wishlistIds = new Set(data.ids); }
    catch (err) { toast(err.message); }
  } else {
    items = allProducts.filter(p => wishlistIds.has(p.id));
    if (!items.length && wishlistIds.size) {
      const data = await api('/api/products').catch(() => ({products:[]}));
      items = data.products.filter(p => wishlistIds.has(p.id));
    }
  }
  $('wishlistGrid').innerHTML = items.map((p,i) => cardHtml(p,i)).join('');
  $('wishlistEmpty').classList.toggle('hidden', items.length > 0);
  observeReveals();
}

/* ---------- cart ---------- */
function findProduct(id) {
  return allProducts.find(x => x.id === id) || products.find(x => x.id === id) ||
    (detailProduct && detailProduct.id === id ? detailProduct : null);
}
function saveCart() { localStorage.setItem('velora_cart', JSON.stringify(cart)); renderCart(); }
function addToCart(id, qty) {
  const p = findProduct(id);
  if (!p) return;
  const line = cart.find(x => x.product_id === id);
  if (line) line.quantity = Math.min(p.stock, line.quantity + qty);
  else cart.push({ product_id: id, name: p.name, price: p.price, icon: p.icon, image_url: p.image_url || '', image_path: p.image_path || '', category: p.category, stock: p.stock, quantity: qty });
  appliedCoupon = null;
  saveCart(); toast(p.name + ' added to cart');
}
function setQty(id, qty) {
  const line = cart.find(x => x.product_id === id);
  if (!line) return;
  if (qty < 1) cart = cart.filter(x => x.product_id !== id);
  else line.quantity = Math.min(line.stock, qty);
  appliedCoupon = null;
  saveCart();
}
function cartTotals() {
  const subtotal = Math.round(cart.reduce((s, x) => s + x.price * x.quantity, 0) * 100) / 100;
  const discount = appliedCoupon ? Math.min(appliedCoupon.discount, subtotal) : 0;
  const delivery = cart.length === 0 || (subtotal - discount) >= 5000 ? 0 : 250;
  return { subtotal, discount, delivery, total: subtotal - discount + delivery };
}
function renderCart() {
  const count = cart.reduce((s, x) => s + x.quantity, 0);
  $('cartCount').textContent = count;
  const bn = $('bnCartCount'); if (bn) bn.textContent = count ? `(${count})` : '';
  const t = cartTotals();
  $('shipProgress').innerHTML = cart.length
    ? (t.delivery === 0
      ? `<p><strong>FREE delivery unlocked</strong> — nicely done.</p><div class="bar"><i style="width:100%"></i></div>`
      : `<p>Add <strong>${money(5000 - (t.subtotal - t.discount))}</strong> more for FREE delivery</p><div class="bar"><i style="width:${Math.min(100, (t.subtotal - t.discount) / 50)}%"></i></div>`)
    : '';
  $('cartItems').innerHTML = cart.length ? cart.map(x => `<div class="cart-item">
    <img src="${esc(imgOf(x))}" ${fb(x)} alt="${esc(x.name)}">
    <div><h4>${esc(x.name)}</h4><p class="muted" style="font-weight:700">${money(x.price)}</p>
    <span class="mini-qty"><button onclick="setQty(${Number(x.product_id)},${Number(x.quantity) - 1})" aria-label="Decrease">−</button><strong>${Number(x.quantity)}</strong>
    <button onclick="setQty(${Number(x.product_id)},${Number(x.quantity) + 1})" aria-label="Increase">+</button></span></div>
    <button class="remove" onclick="setQty(${Number(x.product_id)},0)">Remove</button></div>`).join('')
    : '<p class="empty">Your cart is empty.<br><span style="font-size:14px">The short shelf is waiting.</span></p>';
  $('cartFoot').innerHTML = cart.length ? `
    <div class="summary-line"><span>Subtotal</span><span>${money(t.subtotal)}</span></div>
    ${t.discount ? `<div class="summary-line"><span>Coupon ${esc(appliedCoupon.code)}</span><span>−${money(t.discount)}</span></div>` : ''}
    <div class="summary-line"><span>Delivery</span><span>${t.delivery === 0 ? 'FREE' : money(t.delivery)}</span></div>
    <div class="summary-total"><span>Total</span><span>${money(t.total)}</span></div>
    <button class="btn-dark big" style="margin-top:16px" onclick="goCheckout()">Checkout</button>
    <p class="muted" style="text-align:center;font-size:13px;margin-top:10px">Guest checkout available — no account needed</p>` : '';
}
function toggleCart(open) {
  $('cartDrawer').classList.toggle('open', open);
  $('cartOverlay').classList.toggle('hidden', !open);
  document.body.style.overflow = open ? 'hidden' : '';
}
function goCheckout() { toggleCart(false); checkoutKey = null; showView('checkout'); }
async function renderCheckout() {
  const t = cartTotals();
  $('checkoutSummary').innerHTML = '<h3 style="font-size:26px;margin-bottom:14px">Order Summary</h3>' +
    (cart.length ? cart.map(x => `<div class="summary-line"><span>${esc(x.name)} × ${x.quantity}</span><span>${money(x.price * x.quantity)}</span></div>`).join('') +
    `<div class="summary-line"><span>Subtotal</span><span>${money(t.subtotal)}</span></div>` +
    (t.discount ? `<div class="summary-line"><span>Coupon ${esc(appliedCoupon.code)}</span><span>−${money(t.discount)}</span></div>` : '') +
    `<div class="summary-line"><span>Delivery</span><span>${t.delivery === 0 ? 'FREE' : money(t.delivery)}</span></div>
     <div class="summary-total"><span>Total</span><span>${money(t.total)}</span></div>
     <p class="muted" style="margin-top:14px;font-size:13.5px;line-height:1.6">Final price, coupon and stock are verified on our server when you place the order.</p>`
    : '<p class="muted">Your cart is empty.</p>');
  const sel = $('co-payment');
  sel.innerHTML = storeConfig.payment_methods.map(m => `<option value="${esc(m.id)}">${esc(m.label)}</option>`).join('');
  onPaymentChange();
  $('guestNote').classList.toggle('hidden', !!user);
  $('saveAddrRow').classList.toggle('hidden', !user);
  if (user) {
    if (!$('co-name').value) $('co-name').value = user.name;
    if (!$('co-email').value) $('co-email').value = user.email;
    try {
      const a = await api('/api/me/address');
      if (a.phone && !$('co-phone').value) $('co-phone').value = a.phone;
      if (a.address && !$('co-address').value) $('co-address').value = a.address;
      if (a.city && !$('co-city').value) $('co-city').value = a.city;
    } catch (e) { /* saved address is optional */ }
  }
}
function onPaymentChange() {
  const m = storeConfig.payment_methods.find(x => x.id === $('co-payment').value);
  $('payNote').textContent = m ? ((m.number ? m.number + ' · ' : '') + (m.note || '')) : '';
  $('txnField').classList.toggle('hidden', !m || m.id === 'Cash on Delivery');
}
async function applyCoupon() {
  const code = $('co-coupon').value.trim();
  const msg = $('couponMsg');
  if (!code) return;
  try {
    const data = await api('/api/coupons/validate', { method:'POST', body: JSON.stringify({ code, subtotal: cartTotals().subtotal }) });
    appliedCoupon = { code: data.code, discount: data.discount };
    msg.textContent = `Coupon ${data.code} applied — you save ${money(data.discount)}.`;
    msg.classList.remove('hidden');
    renderCart(); renderCheckout();
  } catch (err) {
    appliedCoupon = null;
    msg.textContent = err.message;
    msg.classList.remove('hidden');
    renderCart();
  }
}
async function placeOrder(e) {
  e.preventDefault();
  if (!cart.length) { $('checkoutError').textContent = 'Your cart is empty.'; return; }
  $('checkoutError').textContent = '';
  const btn = $('placeBtn'); btn.disabled = true; btn.textContent = 'Placing order...';
  if (!checkoutKey) checkoutKey = 'web-' + Date.now() + '-' + Math.random().toString(36).slice(2, 10);
  try {
    const data = await api('/api/orders', { method: 'POST', body: JSON.stringify({
      items: cart.map(x => ({ product_id: x.product_id, quantity: x.quantity })),
      customer_name: $('co-name').value, phone: $('co-phone').value,
      address: $('co-address').value, city: $('co-city').value,
      email: $('co-email').value, payment_method: $('co-payment').value,
      payment_reference: $('co-txn').value,
      coupon_code: appliedCoupon ? appliedCoupon.code : '',
      save_address: user ? $('co-save-address').checked : false,
      idempotency_key: checkoutKey
    })});
    cart = []; appliedCoupon = null; checkoutKey = null; saveCart();
    $('successContent').innerHTML = `<div class="tick">&#10003;</div><h2>Order placed, <em>thank you.</em></h2>
      <p class="muted" style="line-height:1.8">Order <strong>#${data.order.id}</strong> · Total <strong>${money(data.total)}</strong>${data.delivery === 0 ? ' · FREE delivery' : ''}${data.discount ? ` · Coupon saved ${money(data.discount)}` : ''}<br>
      Delivery to ${esc(data.order.address)}, ${esc(data.order.city)}.<br>We will call ${esc(data.order.phone)} to confirm.
      ${user ? '' : `<br>Save your order number <strong>#${data.order.id}</strong> — track it anytime from My Orders with your phone number.`}</p>
      <button class="btn-dark" onclick="showView('orders')">View My Orders</button>
      <button class="btn-dark" style="background:transparent;color:var(--ink);border:1px solid var(--ink)" onclick="goShop()">Continue Shopping</button>`;
    showView('success');
    allProducts = []; loadProducts();
  } catch (err) { $('checkoutError').textContent = err.message; }
  btn.disabled = false; btn.textContent = 'Place Order';
}

/* ---------- orders ---------- */
function fmtDate(s) {
  if (!s) return '';
  let iso = String(s);
  if (!iso.endsWith('Z') && !/[+-]\d\d:?\d\d$/.test(iso)) iso = iso.replace(' ', 'T') + 'Z';
  const d = new Date(iso);
  if (isNaN(d)) return esc(s);
  return d.toLocaleString('en-PK', { timeZone:'Asia/Karachi', day:'numeric', month:'short', year:'numeric', hour:'numeric', minute:'2-digit' }) + ' PKT';
}
function timelineHtml(o) {
  const steps = ['Placed','Shipped','Delivered'];
  const hist = {}; (o.status_history || []).forEach(h => hist[h.status] = h.at);
  if (o.status === 'Cancelled') {
    return `<div class="timeline"><div class="tl-step done"><i></i><span>Placed<small>${fmtDate(hist.Placed || o.created_at)}</small></span></div>
      <div class="tl-step cancelled"><i></i><span>Cancelled<small>${fmtDate(hist.Cancelled || '')}</small></span></div></div>`;
  }
  const idx = steps.indexOf(o.status);
  return `<div class="timeline">${steps.map((st,i) =>
    `<div class="tl-step ${i<=idx?'done':''}"><i></i><span>${st}<small>${hist[st] ? fmtDate(hist[st]) : (i===0 ? fmtDate(o.created_at) : 'Pending')}</small></span></div>`).join('')}</div>`;
}
function orderCardHtml(o, canCancel) {
  return `<div class="order-card">
    <div class="order-head"><strong style="font-family:var(--serif);font-size:22px">Order #${o.id}</strong>
    <span class="muted">${fmtDate(o.created_at)}</span>
    <span class="status">${esc(o.status)}</span><strong style="margin-left:auto;font-family:var(--serif);font-size:22px">${money(o.total)}</strong></div>
    ${timelineHtml(o)}
    ${o.items.map(i => `<div class="summary-line"><span>${esc(i.product_name)} × ${i.quantity}</span><span>${money(i.price * i.quantity)}</span></div>`).join('')}
    ${Number(o.discount) > 0 ? `<div class="summary-line"><span>Coupon ${esc(o.coupon_code)}</span><span>−${money(o.discount)}</span></div>` : ''}
    <div class="summary-line"><span>Delivery</span><span>${Number(o.delivery_fee)===0?'FREE':money(o.delivery_fee)}</span></div>
    <p class="muted" style="margin-top:12px">${esc(o.customer_name)} · ${esc(o.address)}, ${esc(o.city)} · ${esc(o.phone)} · ${esc(o.payment_method)}</p>
    ${canCancel && o.status === 'Placed' ? `<button class="chip danger" style="margin-top:12px" onclick="cancelOrder(${o.id})">Cancel this order</button>` : ''}
    ${o.status === 'Delivered' ? `<p class="muted" style="margin-top:10px">Delivered — you can now leave a verified review on the product page.</p>` : ''}
  </div>`;
}
async function loadOrders() {
  if (!user) {
    $('ordersList').innerHTML = '<div class="card"><p>Log in to see orders placed with your account — or track a guest order below.</p><br><button class="btn-dark" onclick="openAuth(\'login\')">Log In</button></div>';
    return;
  }
  $('ordersList').innerHTML = '<div class="skeleton"></div>';
  try {
    const { orders } = await api('/api/orders');
    $('ordersList').innerHTML = orders.length ? orders.map(o => orderCardHtml(o, true)).join('')
    : '<div class="card"><p>No orders yet — your first piece is waiting.</p><br><button class="btn-dark" onclick="goSection(\'collection\')">Start Shopping</button></div>';
  } catch (err) { $('ordersList').innerHTML = `<div class="card"><p class="error">${esc(err.message)}</p></div>`; }
}
async function cancelOrder(id) {
  if (!confirm('Cancel order #' + id + '? Stock will be returned to the store.')) return;
  try { await api(`/api/orders/${id}/cancel`, { method:'POST' }); toast('Order cancelled'); loadOrders(); allProducts=[]; loadProducts(); }
  catch (err) { toast(err.message); }
}
async function trackGuestOrder() {
  const id = $('track-id').value, phone = $('track-phone').value.trim();
  if (!id || !phone) { $('trackResult').innerHTML = '<p class="error">Enter order number and phone.</p>'; return; }
  try {
    const { order } = await api(`/api/orders/track?id=${encodeURIComponent(id)}&phone=${encodeURIComponent(phone)}`);
    $('trackResult').innerHTML = orderCardHtml(order, false);
  } catch (err) { $('trackResult').innerHTML = `<p class="error">${esc(err.message)}</p>`; }
}

/* ---------- trust pages ---------- */
const TRUST = {
  returns: ['Returns & Exchange', `<p>We want every VELORA piece to reach you exactly as described.</p>
    <h3>Damaged or wrong item</h3><p>If your order arrives damaged, defective, or different from what you ordered, contact us within <strong>7 days of delivery</strong> with your order number and a photo of the issue. We will arrange an exchange or a refund.</p>
    <h3>Change of mind</h3><p>Unused items in original packaging can be exchanged within 7 days of delivery. Return delivery charges for change-of-mind exchanges are paid by the customer.</p>
    <h3>Refunds</h3><p>Approved refunds for Cash on Delivery orders are sent via bank transfer or mobile wallet after we receive and check the returned item, usually within 5 working days.</p>
    <h3>How to start</h3><p>Keep your order number ready (from My Orders or your confirmation) and reach us through the contact options on this store.</p>`],
  privacy: ['Privacy Policy', `<p>VELORA collects only what is needed to run the store.</p>
    <h3>What we collect</h3><p>Account name and email, delivery name, address, city and phone for orders, and order history. Guest checkout needs no account; an email is optional and only used for order updates.</p>
    <h3>How it is used</h3><p>To process and deliver orders, send order and password-reset emails, prevent fraud, and improve the store. We do not sell your personal information.</p>
    <h3>Payments</h3><p>Cash on Delivery is our standard payment method. We never ask for card numbers on this website.</p>
    <h3>Your choices</h3><p>You can update your saved address at checkout. To request deletion of your account data, contact the store with your account email.</p>`],
  terms: ['Terms of Service', `<p>By ordering from VELORA you agree to these terms.</p>
    <h3>Orders & pricing</h3><p>Prices and stock are verified on our server at checkout. If an item is out of stock or a pricing error occurs, we may cancel the order and inform you before dispatch.</p>
    <h3>Delivery</h3><p>Delivery is free on orders of Rs 5,000 or more after discounts, otherwise a flat Rs 250. Estimated delivery is 2–5 working days depending on your city.</p>
    <h3>Payment</h3><p>Cash on Delivery is available nationwide. Where manual mobile-wallet payment is offered at checkout, orders are dispatched after payment verification.</p>
    <h3>Cancellation</h3><p>You can cancel your own order from My Orders before it ships. Repeated fake orders may be blocked.</p>
    <h3>Reviews</h3><p>Product reviews can only be written by customers whose order for that product was delivered, so ratings reflect real purchases.</p>`],
};
function showTrust(page, push = true) {
  const [title, body] = TRUST[page] || TRUST.returns;
  if (push) history.pushState({}, '', '/' + page);
  document.title = title + ' — VELORA';
  $('trustContent').innerHTML = `<p class="eyebrow">VELORA</p><h1 style="font-size:clamp(34px,5vw,54px);margin:12px 0 24px">${title}</h1>${body}`;
  showView('trust');
}

/* ---------- auth ---------- */
function renderAuth() {
  $('authArea').innerHTML = user
    ? `<span class="user-chip"><span class="hi">Hi, ${esc(user.name.split(' ')[0])}</span><button onclick="logout()">Logout</button></span>`
    : `<button class="login-btn" onclick="openAuth('login')">Log In</button>`;
}
function openAuth(mode) {
  authMode = mode;
  $('authModal').classList.remove('hidden');
  $('authError').textContent = '';
  $('authSuccess').textContent = '';
  $('authSuccess').classList.add('hidden');
  $('nameField').classList.toggle('hidden', mode !== 'register');
  $('passwordField').classList.toggle('hidden', mode === 'forgot');
  $('auth-password').required = mode !== 'forgot';
  $('forgotRow').classList.toggle('hidden', mode !== 'login');
  $('authTitle').textContent = mode === 'login' ? 'Welcome back' : mode === 'register' ? 'Create your account' : 'Forgot password?';
  $('authSub').textContent = mode === 'login' ? 'Log in to place and track your orders.'
    : mode === 'register' ? 'Register to track orders, save addresses and write verified reviews.'
    : 'Enter your account email and we will send you a link to choose a new password.';
  $('authSubmit').textContent = mode === 'login' ? 'Log In' : mode === 'register' ? 'Register' : 'Send Reset Link';
  $('authSwitch').innerHTML = mode === 'login'
    ? `New here? <button onclick="openAuth('register')">Create account</button>`
    : mode === 'register'
    ? `Already have an account? <button onclick="openAuth('login')">Log in</button>`
    : `Remembered it? <button onclick="openAuth('login')">Log in</button>`;
}
function closeAuth() { $('authModal').classList.add('hidden'); }
async function submitAuth(e) {
  e.preventDefault();
  $('authError').textContent = '';
  $('authSuccess').textContent = '';
  $('authSuccess').classList.add('hidden');
  try {
    if (authMode === 'forgot') {
      const data = await api('/api/auth/forgot-password', { method: 'POST', body: JSON.stringify({ email: $('auth-email').value }) });
      const box = $('authSuccess');
      box.textContent = data.message || 'If an account exists for that email, a password reset link has been sent.';
      if (data.dev_reset_link) {
        box.appendChild(document.createElement('br'));
        const link = document.createElement('a');
        link.href = data.dev_reset_link;
        link.textContent = 'Open reset link (local dev only)';
        box.appendChild(link);
      }
      box.classList.remove('hidden');
      return;
    }
    const body = { email: $('auth-email').value, password: $('auth-password').value };
    if (authMode === 'register') body.name = $('auth-name').value;
    const data = await api('/api/auth/' + authMode, { method: 'POST', body: JSON.stringify(body) });
    token = data.token; user = data.user;
    localStorage.setItem('velora_token', token); localStorage.setItem('velora_user', JSON.stringify(user));
    closeAuth(); renderAuth(); toast('Welcome, ' + user.name);
    syncWishlist();
    if (cart.length && !$('view-checkout').classList.contains('hidden')) renderCheckout();
  } catch (err) { $('authError').textContent = err.message; }
}
async function syncWishlist() {
  if (!user) return;
  try { const data = await api('/api/wishlist'); wishlistIds = new Set(data.ids); loadProducts(); } catch (e) {}
}
function logout() {
  token = ''; user = null;
  localStorage.removeItem('velora_token'); localStorage.removeItem('velora_user');
  wishlistIds = new Set(JSON.parse(localStorage.getItem('velora_wishlist') || '[]'));
  renderAuth(); goShop(); toast('Logged out'); loadProducts();
}

/* ---------- centre stage ---------- */
let stageItems = [], stageIndex = 0, stageTimer = null;
function renderStage() {
  const top = [...allProducts].sort((a, b) => (b.review_count - a.review_count) || ((b.rating||0)-(a.rating||0)) || a.id - b.id).slice(0, 5);
  if (!top.length) return;
  stageItems = top;
  $('stage').innerHTML = top.map((p, i) => `<div class="stage-item" data-i="${i}">${visual(p)}
    <div class="stage-body"><h3>${esc(p.name)}</h3>
    <p>${ratingHtml(p)} <span class="muted">· ${esc(p.category)}</span></p>
    <p class="price" style="margin:10px 0 18px">${money(p.price)}</p>
    <button class="add-btn" onclick="addToCart(${p.id},1)" ${p.stock===0?'disabled':''}>Add to Cart</button>
    <button class="add-btn" style="background:transparent;color:var(--ink);border:1px solid var(--line);margin-left:8px" onclick="openProduct(${p.id})">Details</button>
    </div></div>`).join('');
  $('stageDots').innerHTML = top.map((_, i) => `<button aria-label="Show product ${i + 1}" onclick="setStage(${i},true)"></button>`).join('');
  setStage(0);
  clearInterval(stageTimer);
  stageTimer = setInterval(() => setStage((stageIndex + 1) % stageItems.length), 4200);
}
function setStage(i, manual) {
  if (!stageItems.length) return;
  stageIndex = (i + stageItems.length) % stageItems.length;
  document.querySelectorAll('.stage-item').forEach((el, j) => {
    let off = j - stageIndex;
    if (off > stageItems.length / 2) off -= stageItems.length;
    if (off < -stageItems.length / 2) off += stageItems.length;
    el.style.transform = `translate(-50%,-50%) translateX(${off * 64}%) rotateY(${-off * 36}deg) scale(${off === 0 ? 1 : 0.76})`;
    el.style.opacity = Math.abs(off) > 1 ? '0' : off === 0 ? '1' : '0.5';
    el.style.zIndex = String(10 - Math.abs(off));
    el.style.pointerEvents = off === 0 ? 'auto' : 'none';
  });
  document.querySelectorAll('#stageDots button').forEach((d, j) => d.classList.toggle('on', j === stageIndex));
  if (manual) { clearInterval(stageTimer); stageTimer = setInterval(() => setStage(stageIndex + 1), 4200); }
}
function stepStage(d) { setStage(stageIndex + d, true); }

/* ---------- scroll reveals ---------- */
const revealIO = new IntersectionObserver((entries) => {
  for (const e of entries) if (e.isIntersecting) { e.target.classList.add('in'); revealIO.unobserve(e.target); }
}, { threshold: 0.1 });
function observeReveals() {
  document.querySelectorAll('.reveal:not(.in), .product:not(.in)').forEach(el => revealIO.observe(el));
}
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') { toggleCart(false); closeAuth(); } });

async function init() {
  renderAuth(); renderCart(); observeReveals();
  try {
    storeConfig = await api('/api/config');
    if (storeConfig.whatsapp_number) {
      $('waFloat').innerHTML = `<a class="wa-float" target="_blank" rel="noopener" aria-label="Chat on WhatsApp" href="https://wa.me/${storeConfig.whatsapp_number}?text=${encodeURIComponent('Hi VELORA, I have a question about an order.')}">WhatsApp</a>`;
    }
  } catch (e) { /* config is optional; COD default stands */ }
  await loadProducts();
  if (user) syncWishlist();
  const m = location.pathname.match(/^\/product\/(\d+)$/);
  if (m) openProduct(Number(m[1]), false);
  else if (['/returns','/privacy','/terms'].includes(location.pathname)) showTrust(location.pathname.slice(1), false);
  else if (location.pathname === '/wishlist') showView('wishlist');
}
init();

/* ---------- polish: header shadow + reveal stagger ---------- */
(function(){
  const header=document.getElementById('header');
  const onScroll=()=>header&&header.classList.toggle('scrolled',window.scrollY>24);
  window.addEventListener('scroll',onScroll,{passive:true});onScroll();
})();
