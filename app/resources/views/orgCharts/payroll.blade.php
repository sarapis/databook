	<div class="chartCard">
		<ul class="nav nav-tabs mb-2" id="graphs-tab" role="tablist">
		  <li class="nav-item" role="presentation">
			<a class="nav-link active" id="chart-tab" data-bs-toggle="pill" href="#pills-chart" role="tab" aria-controls="pills-chart" aria-selected="true">Sum Total Paid per Fiscal Year</a>
		  </li>
		</ul>
		<div class="tab-content" id="pills-tabContent">
		  <div class="tab-pane fade show active" id="pills-chart" role="tabpanel" aria-labelledby="chart-tab">
			  <canvas id="spendingsChart" height="200" style="width:100%; height:200px;"></canvas>
		  </div>
		</div>		
	</div>


	<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/3.8.0/chart.min.js" integrity="sha512-sW/w8s4RWTdFFSduOTGtk4isV1+190E/GghVffMA9XczdJ2MDzSzLEubKAs5h0wzgSJOQTRYyaz73L3d6RtJSg==" crossorigin="anonymous" referrerpolicy="no-referrer"></script>
	<script>if(window.DBChart&&window.Chart)DBChart.apply(window.Chart);</script>
	<script src="https://cdn.jsdelivr.net/npm/chartjs-plugin-datalabels@2.0.0"></script>
	
	<script>
		function pubDateFilterChange() {}

		$(document).ready(function() {
			var canvas1 = document.getElementById("spendingsChart");
			var config1 = {
				type: 'bar',
				data: {
					labels: [],
					datasets: []
				},
				options: {
				  responsive: false,
				  elements: { 
					point: {
					  radius: 4,
					  hitRadius: 3,
					  hoverRadius: 3
					} 
				  },
				  plugins: {
					  legend: {
						display: true,
						position: 'top',
						align: 'end',
						labels: {boxHeight: 2},
						usePointStyle: true,
					  },
					  tooltip: {
						backgroundColor: 'rgba(255, 255, 255, 0.9)',
						сolor: 'black',
						displayColors: false,
						bodyFontSize: 14,
						callbacks: {
						  label: function(tooltipItems, data) { 
							return '$' + tooltipItems.formattedValue;
						  },
						  title: function(tooltipItems, data) { 
							return '';
						  },
						  labelTextColor: function(context) {
							return '#444';
						  }
						}
					  },
				  },
				  scales: {
					x: {
					  display: true,
					  grid: {display: false},
					  stacked: true,
					},
					y: {
					  display: true,
					  position: 'left',
					  grid: {display: false},
					  beginAtZero: true,
					  ticks: {
						callback: function(value, index, ticks) {
							return '$' + Chart.Ticks.formatters.numeric.apply(this, [value, index, ticks]);
						}
					  },
					  stacked: true
					}
				  }
				},
			};
			window.chart1 = new Chart(canvas1, config1);
			
			graphsUpdate()
		})

		// ⚠ Every fiscal year of this org's payroll, summed by the api. Until
		// 2026-10-19 this summed the TABLE: one 10,000-row page of text amounts,
		// so a large agency's chart showed part of one year —
		// test_org_people_tabs.py.
		function graphsUpdate() {
			fapireq({{ Js::from($payrollStatsUrl) }}, function (resp) {
				// A failed request is not an empty payroll: say so, never hide the card.
				if (resp.error || resp.unexpected) {
					$('#pills-chart').html('<p class="db-muted small my-3">The yearly payroll totals could not be loaded.</p>')
					return
				}
				var rows = Array.isArray(resp.data) ? resp.data : []
				var rr = {'labels': [], 'values': {'gross': [], 'ot': [], 'other': []}}
				rows.forEach(function (r) {
					rr.labels.push(r['year'])
					rr.values['gross'].push(parseFloat(r['gross']) || 0)
					rr.values['ot'].push(parseFloat(r['ot']) || 0)
					rr.values['other'].push(parseFloat(r['other']) || 0)
				})
				chartUpd(window.chart1, rr)
			})
		}


		function chartUpd(chart, data) {
			var colors = ['#90C3C8', '#1f5673', '#759FBC', '#B9B8D3']
			if (data.values['gross'].length) {
				chart.data.labels = data.labels
				chart.data.datasets = [
						{
						  label: 'Sum Gross Paid by Fiscal Year',
						  data: data.values['gross'],
						  backgroundColor: colors[0],
						},
						{
						  label: 'Sum OT Paid by Fiscal Year',
						  data: data.values['ot'],
						  backgroundColor: colors[1],
						},
						{
						  label: 'Sum Total Other Pay by Fiscal Year',
						  data: data.values['other'],
						  backgroundColor: colors[2],
						},
					]
				chart.update();
			} else {
				$('.chartCard').hide();
			}
		}
		
	</script>
