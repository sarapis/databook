{{-- Dropdown category tabs (.db-tab-dd) — profile section navs (org/title/district).
     Links inside are real <a href> sub-routes; this is progressive enhancement only.
     One menu open at a time; click-outside + Esc close; arrow keys navigate. --}}
<script>
(function(){
	var dds = Array.prototype.slice.call(document.querySelectorAll('.db-tab-dd'));
	if(!dds.length) return;
	function items(dd){ return Array.prototype.slice.call(dd.querySelectorAll('.db-tab-menu [role="menuitem"]')); }
	function close(dd){
		dd.classList.remove('is-open');
		var b=dd.querySelector('[data-dd]'); if(b) b.setAttribute('aria-expanded','false');
	}
	function closeAll(except){ dds.forEach(function(d){ if(d!==except) close(d); }); }
	function open(dd){
		closeAll(dd);
		dd.classList.add('is-open');
		var b=dd.querySelector('[data-dd]'); if(b) b.setAttribute('aria-expanded','true');
	}
	dds.forEach(function(dd){
		var btn=dd.querySelector('[data-dd]');
		if(!btn) return;
		btn.addEventListener('click', function(e){
			e.preventDefault();
			if(dd.classList.contains('is-open')){ close(dd); } else { open(dd); }
		});
		btn.addEventListener('keydown', function(e){
			if(e.key==='Enter'||e.key===' '||e.key==='ArrowDown'){
				e.preventDefault(); open(dd);
				var it=items(dd); if(it[0]) it[0].focus();
			} else if(e.key==='Escape'){ close(dd); }
		});
		items(dd).forEach(function(item, i, arr){
			item.addEventListener('keydown', function(e){
				if(e.key==='ArrowDown'){ e.preventDefault(); (arr[i+1]||arr[0]).focus(); }
				else if(e.key==='ArrowUp'){ e.preventDefault(); (arr[i-1]||arr[arr.length-1]).focus(); }
				else if(e.key==='Escape'){ e.preventDefault(); close(dd); btn.focus(); }
			});
		});
	});
	document.addEventListener('click', function(e){
		if(!e.target.closest || !e.target.closest('.db-tab-dd')) closeAll(null);
	});
	document.addEventListener('keydown', function(e){ if(e.key==='Escape') closeAll(null); });
})();
</script>
