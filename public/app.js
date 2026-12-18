const $ = (id) => document.getElementById(id);
const money = (n) => 'Rs ' + Number(n).toLocaleString('en-PK');
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const IMG = {headphones:'assets/headphones.jpg',watch:'assets/watch.jpg',keyboard:'assets/keyboard.jpg',backpack:'assets/backpack.jpg',lamp:'assets/lamp.jpg',earbuds:'assets/earbuds.jpg',mouse:'assets/mouse.jpg',bottle:'assets/bottle.jpg',speaker:'assets/speaker.jpg',camera:'assets/camera.jpg',chair:'assets/chair.jpg',hub:'assets/hub.jpg'};
const imgOf = (p) => IMG[p.icon] || 'assets/hero.jpg';
const FALLBACK = {headphones:'photo-1505740420928-5e560c06d30e',watch:'photo-1523275335684-37898b6baf30',keyboard:'photo-1587829741301-dc798b83add3',backpack:'photo-1553062407-98eeb64c6a62',lamp:'photo-1507473885765-e6ed057f782c',earbuds:'photo-1590658268037-6bf12165a8df',mouse:'photo-1527864550417-7fd91fc51a46',bottle:'photo-1602143407151-7111542de6e8',speaker:'photo-1608043152269-423dbba4e7e1',camera:'photo-1520390138845-fd2d229dd553',chair:'photo-1592078615290-033ee584e267',hub:'photo-1588508065123-287b28e013da'};
const fb = (p) => `onerror="this.onerror=null;this.src='https://images.unsplash.com/${FALLBACK[p.icon] || 'photo-1484704849700-f032a568e944'}?w=900&q=80&auto=format&fit=crop'"`;
let allProducts = [], products = [], activeCategory = 'All', categoryList = ['All'];
let cart = JSON.parse(localStorage.getItem('velora_cart') || '[]');
let user = JSON.parse(localStorage.getItem('velora_user') || 'null');
let token = localStorage.getItem('velora_token') || '';
let authMode = 'login', detailQty = 1, detailProduct = null, searchTimer = null;

function visual(p) {
  return `<div class="visual"><img src="${imgOf(p)}" ${fb(p)} alt="${esc(p.name)}" loading="lazy">
    <span class="cat-tag">${esc(p.category)}</span>
    ${p.stock <= 15 && p.stock > 0 ? `<span class="stock-tag">Only ${p.stock} left</span>` : ''}
    ${p.stock === 0 ? `<span class="stock-tag">Sold out</span>` : ''}</div>`;
}
function toast(msg) { const t = $('toast'); t.textContent = msg; t.classList.remove('hidden'); clearTimeout(t._h); t._h = setTimeout(() => t.classList.add('hidden'), 2600); }
async function api(path, options = {}) {
  const res = await fetch(path, { ...options, headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: 'Bearer ' + token } : {}), ...(options.headers || {}) } });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || 'Something went wrong.');
  return data;
}
function showView(name) {
  for (const v of ['shop','detail','checkout','orders','success']) $('view-' + v).classList.toggle('hidden', v !== name);
  window.scrollTo({ top: 0, behavior: 'smooth' });
  if (name === 'orders') loadOrders();
  if (name === 'checkout') renderCheckout();
}
function goShop() { showView('shop'); }
function goSection(id) {
  showView('shop');
  setTimeout(() => { const el = $(id); if (el) el.scrollIntoView({ behavior: 'smooth' }); }, 60);
}
function focusSearch() { goSection('collection'); setTimeout(() => $('search').focus(), 650); }
function debouncedLoad() { clearTimeout(searchTimer); searchTimer = setTimeout(loadProducts, 220); }

async function loadProducts() {
  const q = new URLSearchParams({ search: $('search').value, category: activeCategory, sort: $('sort').value });
  const data = await api('/api/products?' + q);
  products = data.products;
  if (!allProducts.length && activeCategory === 'All' && !$('search').value) { allProducts = products; renderStage(); }
  categoryList = ['All', ...data.categories];
  $('categoriesBar').innerHTML = categoryList.map((c, i) =>
    `<button class="chip ${c === activeCategory ? 'active' : ''}" onclick="setCategoryByIndex(${i})">${esc(c)}</button>`).join('');
  $('resultCount').textContent = products.length === 1 ? 'Showing 1 piece' : `Showing ${products.length} pieces`;
  $('productGrid').innerHTML = products.map((p, i) => cardHtml(p, i)).join('');
  $('emptyMsg').classList.toggle('hidden', products.length > 0);
  observeReveals();
}
function setCategory(c, scroll) {
  activeCategory = c;
  loadProducts();
  if (scroll) goSection('collection');
}
function setCategoryByIndex(i) { setCategory(categoryList[i] || 'All'); }
function cardHtml(p, i = 0) {
  const dir = i % 3 === 0 ? 'reveal-l' : i % 3 === 2 ? 'reveal-r' : 'reveal-c';
  return `<article class="product ${dir}">${visual(p)}<div class="product-body">
    <h3 onclick="openProduct(${p.id})">${esc(p.name)}</h3>
    <p class="rating">&#9733; ${p.rating} <span class="muted">· ${p.stock} in stock</span></p>
    <p class="desc">${esc(p.description)}</p>
    <div class="price-row"><span class="price">${money(p.price)}</span>
    <button class="add-btn" onclick="addToCart(${p.id},1)" ${p.stock === 0 ? 'disabled' : ''}>Add to Cart</button></div>
  </div></article>`;
}
async function openProduct(id) {
  const { product, related } = await api('/api/products/' + id);
  detailProduct = product; detailQty = 1;
  $('detailContent').innerHTML = `<div class="detail">${visual(product)}<div>
    <p class="eyebrow">${esc(product.category.toUpperCase())}</p>
    <h1>${esc(product.name)}</h1>
    <p class="rating">&#9733; ${product.rating} <span class="muted">· ${product.stock} in stock</span></p>
    <p class="desc" style="margin:18px 0;font-size:16.5px">${esc(product.description)}</p>
    <p class="price">${money(product.price)}</p>
    <div><span class="qty"><button onclick="changeQty(-1)" aria-label="Decrease">−</button><strong id="detailQty">1</strong><button onclick="changeQty(1)" aria-label="Increase">+</button></span>
    <button class="btn-dark" style="padding:16px 32px" onclick="addToCart(${product.id}, detailQty); toggleCart(true)" ${product.stock === 0 ? 'disabled' : ''}>Add to Cart</button></div>
    <p class="muted" style="margin-top:18px;line-height:1.7">Free delivery on orders over Rs 5,000 · Flat Rs 250 below that<br>Cash on Delivery available · Price &amp; stock verified on our server</p>
  </div></div>`;
  $('relatedGrid').innerHTML = related.map((p, i) => cardHtml(p, i)).join('') || '<p class="muted">No related products.</p>';
  observeReveals();
  showView('detail');
}
function changeQty(d) {
  detailQty = Math.max(1, Math.min(detailProduct.stock || 1, detailQty + d));
  $('detailQty').textContent = detailQty;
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
  else cart.push({ product_id: id, name: p.name, price: p.price, icon: p.icon, category: p.category, stock: p.stock, quantity: qty });
  saveCart(); toast(p.name + ' added to cart');
}
function setQty(id, qty) {
  const line = cart.find(x => x.product_id === id);
  if (!line) return;
  if (qty < 1) cart = cart.filter(x => x.product_id !== id);
  else line.quantity = Math.min(line.stock, qty);
  saveCart();
}
function cartTotals() {
  const subtotal = cart.reduce((s, x) => s + x.price * x.quantity, 0);
  const delivery = cart.length === 0 || subtotal >= 5000 ? 0 : 250;
  return { subtotal, delivery, total: subtotal + delivery };
}
function renderCart() {
  $('cartCount').textContent = cart.reduce((s, x) => s + x.quantity, 0);
  const t = cartTotals();
  $('shipProgress').innerHTML = cart.length
    ? (t.delivery === 0
      ? `<p><strong>FREE delivery unlocked</strong> — nicely done.</p><div class="bar"><i style="width:100%"></i></div>`
      : `<p>Add <strong>${money(5000 - t.subtotal)}</strong> more for FREE delivery</p><div class="bar"><i style="width:${Math.min(100, t.subtotal / 50)}%"></i></div>`)
    : '';
  $('cartItems').innerHTML = cart.length ? cart.map(x => `<div class="cart-item">
    <img src="${imgOf(x)}" ${fb(x)} alt="${esc(x.name)}">
    <div><h4>${esc(x.name)}</h4><p class="muted" style="font-weight:700">${money(x.price)}</p>
    <span class="mini-qty"><button onclick="setQty(${Number(x.product_id)},${Number(x.quantity) - 1})" aria-label="Decrease">−</button><strong>${Number(x.quantity)}</strong>
    <button onclick="setQty(${Number(x.product_id)},${Number(x.quantity) + 1})" aria-label="Increase">+</button></span></div>
    <button class="remove" onclick="setQty(${Number(x.product_id)},0)">Remove</button></div>`).join('')
    : '<p class="empty">Your cart is empty.<br><span style="font-size:14px">The short shelf is waiting.</span></p>';
  $('cartFoot').innerHTML = cart.length ? `
    <div class="summary-line"><span>Subtotal</span><span>${money(t.subtotal)}</span></div>
    <div class="summary-line"><span>Delivery</span><span>${t.delivery === 0 ? 'FREE' : money(t.delivery)}</span></div>
    <div class="summary-total"><span>Total</span><span>${money(t.total)}</span></div>
    <button class="btn-dark big" style="margin-top:16px" onclick="goCheckout()">Checkout</button>` : '';
}
function toggleCart(open) {
  $('cartDrawer').classList.toggle('open', open);
  $('cartOverlay').classList.toggle('hidden', !open);
  document.body.style.overflow = open ? 'hidden' : '';
}
function goCheckout() {
  toggleCart(false);
  if (!user) { openAuth('login'); toast('Please log in to checkout'); return; }
  showView('checkout');
}
function renderCheckout() {
  const t = cartTotals();
  $('checkoutSummary').innerHTML = '<h3 style="font-size:26px;margin-bottom:14px">Order Summary</h3>' +
    cart.map(x => `<div class="summary-line"><span>${esc(x.name)} × ${x.quantity}</span><span>${money(x.price * x.quantity)}</span></div>`).join('') +
    `<div class="summary-line"><span>Delivery</span><span>${t.delivery === 0 ? 'FREE' : money(t.delivery)}</span></div>
     <div class="summary-total"><span>Total</span><span>${money(t.total)}</span></div>
     <p class="muted" style="margin-top:14px;font-size:13.5px;line-height:1.6">Final price and stock are verified on our server when you place the order.</p>`;
  if (user && !$('co-name').value) $('co-name').value = user.name;
}
async function placeOrder(e) {
  e.preventDefault();
  $('checkoutError').textContent = '';
  const btn = $('placeBtn'); btn.disabled = true; btn.textContent = 'Placing order...';
  try {
    const data = await api('/api/orders', { method: 'POST', body: JSON.stringify({
      items: cart.map(x => ({ product_id: x.product_id, quantity: x.quantity })),
      customer_name: $('co-name').value, phone: $('co-phone').value,
      address: $('co-address').value, city: $('co-city').value, payment_method: $('co-payment').value
    })});
    cart = []; saveCart();
    $('successContent').innerHTML = `<div class="tick">&#10003;</div><h2>Order placed, <em>thank you.</em></h2>
      <p class="muted" style="line-height:1.8">Order <strong>#${data.order.id}</strong> · Total <strong>${money(data.total)}</strong>${data.delivery === 0 ? ' · FREE delivery' : ''}<br>
      Delivery to ${esc(data.order.address)}, ${esc(data.order.city)}.<br>We will call ${esc(data.order.phone)} to confirm.</p>
      <button class="btn-dark" onclick="showView('orders')">View My Orders</button>
      <button class="btn-dark" style="background:transparent;color:var(--ink);border:1px solid var(--ink)" onclick="showView('shop')">Continue Shopping</button>`;
    showView('success');
    allProducts = []; loadProducts();
  } catch (err) { $('checkoutError').textContent = err.message; }
  btn.disabled = false; btn.textContent = 'Place Order';
}

/* ---------- orders ---------- */
async function loadOrders() {
  if (!user) { $('ordersList').innerHTML = '<div class="card"><p>Please log in to see your orders.</p><br><button class="btn-dark" onclick="openAuth(\'login\')">Log In</button></div>'; return; }
  try {
    const { orders } = await api('/api/orders');
    $('ordersList').innerHTML = orders.length ? orders.map(o => `<div class="order-card">
      <div class="order-head"><strong style="font-family:var(--serif);font-size:22px">Order #${o.id}</strong>
      <span class="muted">${esc(o.created_at)} UTC</span>
      <span class="status">${esc(o.status)}</span><strong style="margin-left:auto;font-family:var(--serif);font-size:22px">${money(o.total)}</strong></div>
      ${o.items.map(i => `<div class="summary-line"><span>${esc(i.product_name)} × ${i.quantity}</span><span>${money(i.price * i.quantity)}</span></div>`).join('')}
      <p class="muted" style="margin-top:12px">${esc(o.customer_name)} · ${esc(o.address)}, ${esc(o.city)} · ${esc(o.phone)} · ${esc(o.payment_method)}</p>
    </div>`).join('')
    : '<div class="card"><p>No orders yet — your first piece is waiting.</p><br><button class="btn-dark" onclick="goSection(\'collection\')">Start Shopping</button></div>';
  } catch (err) { $('ordersList').innerHTML = `<div class="card"><p class="error">${esc(err.message)}</p></div>`; }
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
    : mode === 'register' ? 'Register to start shopping in seconds.'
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
      if (data.dev_reset_link) { // local development only; never returned in production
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
    if (cart.length) showView('checkout');
  } catch (err) { $('authError').textContent = err.message; }
}
function logout() {
  token = ''; user = null;
  localStorage.removeItem('velora_token'); localStorage.removeItem('velora_user');
  renderAuth(); showView('shop'); toast('Logged out');
}

/* ---------- centre stage ---------- */
let stageItems = [], stageIndex = 0, stageTimer = null;
function renderStage() {
  const top = [...allProducts].sort((a, b) => b.rating - a.rating || a.id - b.id).slice(0, 5);
  if (!top.length) return;
  stageItems = top;
  $('stage').innerHTML = top.map((p, i) => `<div class="stage-item" data-i="${i}">${visual(p)}
    <div class="stage-body"><h3>${esc(p.name)}</h3>
    <p class="rating">&#9733; ${p.rating} <span class="muted">· ${esc(p.category)}</span></p>
    <p class="price" style="margin:10px 0 18px">${money(p.price)}</p>
    <button class="add-btn" onclick="addToCart(${p.id},1)">Add to Cart</button>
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

renderAuth(); renderCart(); loadProducts(); observeReveals();

/* ---------- polish: header shadow + reveal stagger ---------- */
(function(){
  const header=document.getElementById('header');
  const onScroll=()=>header&&header.classList.toggle('scrolled',window.scrollY>24);
  window.addEventListener('scroll',onScroll,{passive:true});onScroll();
  document.querySelectorAll('.cat-tile,.step').forEach((el,i)=>{el.style.transitionDelay=((i%4)*70)+'ms';});
})();
