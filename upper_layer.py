import sys
import pandas as pd
from pathlib import Path
from pyomo.environ import ConcreteModel, Var, Objective, Constraint, ConstraintList, Binary, SolverFactory, value
import pandas as pd
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from data.system_builder import get_planning_system


def solve_upper_layer(flex_multiplier,forbidden_sets,z2,system):
    
    
    UTE = system["UTE"]
    n_ute = len(system["UTE"])

    # -----------------------------
    # Eólicas (capacidade fixa para (8b) e energia equivalente para (8c))
    # -----------------------------
    wind_units = pd.DataFrame({
        'id':   ['W1', 'W2'],
        'Pmax': [63, 57],      # MW
        'K_i':[1372*3, 2288*3] # h/ano (equivalentes)

    })

    P_wind_total = float(wind_units['Pmax'].sum())    
    CC_wind = 0.4   # exemplo conservador, recomendação da literatura
    P_wind_firm = CC_wind * P_wind_total
    E_wind_total = float((wind_units['Pmax'] * wind_units['K_i']).sum())  # MWh/ano

    # --- HIDRO EXISTENTE ---
    # Exemplo assumindo 1 UHE existente

    uhe = system["UHE"][0]  # usa a UHE do get_system()  

    # Potência máxima (aprox) em MW por período: Engol * Prod      
    P_hydro_MW = uhe["Engol"] * uhe["Prod"]
    
    # Energia firme anual (aprox) pela afluência média limitada ao engolimento
    afl=system['UHE_AFL']
    afl_mean = sum(x["UHE1"] for x in afl) / len(afl)
    v_turb_mean = min(afl_mean, uhe["Engol"])  # respeita engolimento  
    E_hydro_MWh = (v_turb_mean * uhe["Prod"]) * 8760 # Horas-ano
    
    # Flexibilidade hidro (MW por Δt). Para Δt=15min, a contribuição pode ser ~P_hydro_MW
    # Ajuste alpha se quiser conservador
    alpha_flex_h = 0.3 # 20% da potência pode ser usada para flexibilidade (exemplo)
    r_hydro_up_dt = alpha_flex_h * P_hydro_MW
    r_hydro_dn_dt = alpha_flex_h * P_hydro_MW

    # Demanda e reservas
    # -----------------------------

    Dmax=306 # carga max horaria/ cenario rampa max 
    Eyear = 285*8760*0.9 # energia anual ponderação du/fds/feriado
    
    MD    = 0.05     # reserva de capacidade 5%
    Me    = 0.05      # reserva de energia  5%
    Mflex = 0.15   # margem de flexibilidade 15%

    # -----------------------------
    # Flex por faixas (MW por 15 min)
    print(' Calcula requisito rampa sys')
    # -----------------------------
    
    TIME_STEP_MIN = 1
    Rup = system["DGer"]["Rup_faixa"]
    Rdown = system["DGer"]["Rdown_faixa"]

    # apenas faixas realmente existentes
    output_levels = sorted(
        set(Rup.keys()) &
        set(Rdown.keys())
    )

    # Aplica +20% em todas as rampas de subida
    Rup = {k: v * flex_multiplier for k, v in Rup.items()}
    Rdown = {k: v * flex_multiplier for k, v in Rdown.items()}

    # -----------------------------
    # Modelo Pyomo
    # -----------------------------
    model = ConcreteModel()
    I = list(range((n_ute)))  # índices das térmicas (0 a n_ute-1)

    # Variáveis (somente térmicas)
    model.x = Var(I, domain=Binary)   # investe ou não na unidade i

    model.forbidden = ConstraintList()

    if forbidden_sets:
        for bad_set in forbidden_sets:
            model.forbidden.add(
                sum(model.x[i] for i in I if UTE[i]["id"] in bad_set) <= len(bad_set) - 1
            )
            
    def annuity(v, life):
        return v * (1+v)**life / ((1+v)**life - 1)

    # Custo anualizado por MW (Eq. 7) -> C_i [M$/MW/ano]
    C = {
        i: UTE[i]["Custo"] * annuity(UTE[i]["v"], UTE[i]["life"])
        for i in range(n_ute)
    }

    # Aproximação do custo operativo anual na camada de planejamento
    # Unidade: M$/ano
    #theta = model.addVar(
    #    name="theta_operating_cost",
    #    vtype="C",
    #    lb=0.0,
    #)

    # --- OBJETIVO DISCRETO POR USINA ---
    model.obj = Objective(
    expr=sum(C[i] * UTE[i]["Capac"] * model.x[i] for i in range(n_ute) ),
    sense=1
    )

    # 8c
    # --- BALANÇO DE ENERGIA ---
    model.energy_balance = Constraint(
        expr=sum(UTE[i]["K_i"]*0.9*UTE[i]["Capac"]*model.x[i] for i in range(n_ute)) 
        + E_wind_total
        + E_hydro_MWh  >= Eyear*(1+Me)
    )

    # (8b) Potência: térmica + eólica >= Dmax*(1+MD)
    # --- BALANÇO DE POTÊNCIA ---
    model.power_balance = Constraint(
        expr=sum(UTE[i]["Capac"]*model.x[i] for i in range(n_ute)) 
        + P_wind_firm
        + P_hydro_MW >= Dmax*(1+MD)
    )

    # (8a) Flex: converter rampas MW/min -> MW/15 min
    r_up_15 = {i: UTE[i]["RampUp"]   * TIME_STEP_MIN for i in range(n_ute)}
    r_dn_15 = {i: UTE[i]["RampDown"]* TIME_STEP_MIN for i in range(n_ute)}

    for P in output_levels:
        target_up   = Rup[P]   * (1 + Mflex)
        target_down = abs(Rdown[P]) * (1 + Mflex)
        print(
            f"Faixa={P:.3f} MW | "
            f"Rup={Rup[P]:.4f} MW | "
            f"Rdown={Rdown[P]:.4f} MW | "
            f"Target UP={target_up:.4f} MW | "
            f"Target DOWN={target_down:.4f} MW"
        )
        model.add_component(f'flex_up_{P}', Constraint(expr=sum(r_up_15[i]*model.x[i] for i in range(n_ute))
                                                       + r_hydro_up_dt >= target_up))
        model.add_component(f'flex_dn_{P}', Constraint(expr=sum(r_dn_15[i]*model.x[i] for i in range(n_ute)) 
                                                       + r_hydro_dn_dt >= target_down))

    # -----------------------------
    # Seleção automática de solver (sem load_solution=...)
    # -----------------------------
    def pick_solver():
        for cand in ['appsi_highs', 'glpk', 'cbc', 'gurobi']:
            try:
                s = SolverFactory(cand)
                if s is not None and s.available():
                    print(f'Usando solver: {cand}')
                    return s
            except Exception:
                pass
        raise RuntimeError("Nenhum solver disponível. Instale 'highspy' (pip) ou 'glpk/coincbc' (Conda).")

    solver = pick_solver()
    result = solver.solve(
        model,
        load_solutions=True
    )

    print(result.solver.status)
    print(result.solver.termination_condition)

    

    # -----------------------------
    # Imprimindo as Saídas
    # -----------------------------
    chosen = [UTE[i]["id"] for i in range(n_ute) if value(model.x[i]) > 0.5]
    potencias_utes = [UTE[i]["Capac"] for i in range(n_ute) if value(model.x[i]) > 0.5]
    potencias_minimas = [UTE[i]["Gmin"] for i in range(n_ute) if value(model.x[i]) > 0.5]
    ki = [UTE[i]["K_i"] for i in range(n_ute) if value(model.x[i]) > 0.5]
    rampas_utes = [UTE[i]["RampUp"] for i in range(n_ute) if value(model.x[i]) > 0.5]
    ramps_down = [UTE[i]["RampDown"] for i in range(n_ute) if value(model.x[i]) > 0.5]
    #Mvals  = {thermal_units.loc[i,'id']: float(value(model.M[i])) for i in I}
    total_cost = float(value(model.obj))

    print('---> RES OTM: ')
    print("Unidades escolhidas:", chosen)
    print("Potencias UTES:", potencias_utes)
    print("Potencias minimas UTES:", potencias_minimas)
    print("Rampas UTES:", rampas_utes)

    print("Custo anualizado total (M$/ano aprox.):", round(total_cost, 4))

    # Balanço de potencia
    print('---> BP: (MW) ')
    print('Demanda maxima: ',round(Dmax,2))    
    print('Pot Hidro: ',round(P_hydro_MW,2))
    print("Pot UTE: ", round(sum(potencias_utes), 2))
    print("Pot WIND: ", round(P_wind_firm, 2))

    energia_total_ute = sum(p * k for p, k in zip(potencias_utes, ki))

    # Balanço de energia
    print('---> BE: (GW.ano)')
    print('Demanda anual: ',round(Eyear/1000,2))
    print("Contribuição UHE: ",round(E_hydro_MWh/1000,2))
    print("Contribuição UTE: ",round(energia_total_ute/1000,2) )
    print("Contribuição WIND: ", round(E_wind_total/1000,2) )
    
    # Balanço de flex
    print('---> BF: (MW/h) ')
    print('Requisitos',  max(Rup.values()) )
    print('Requisitos', max(Rdown.values()))

    print("Recurso termo: ", round(sum(rampas_utes), 4))
    print("Recurso termo: ", round(sum(ramps_down), 4))

    print('Recurso hidro',r_hydro_up_dt)
    print('Recurso hidro',r_hydro_dn_dt)


    return {
        "selected_ids": chosen,
        "investment_cost": total_cost,
        "x": {
            UTE[i]["id"]: int(value(model.x[i]) > 0.5)
            for i in I
        },
    }



if __name__ == "__main__":

    system=get_planning_system(load_scenario="Maior_Rampa")
    
    solve_upper_layer(2.0,[],0,system) 

    #Unidades escolhidas: ['geramar_ajuste_oil', 'coal_3', 'gas_1', 'gas_2', 'oil_3', 'oil_4']
    #rampas maior_rampa & flex_multiplier=1.0
    #---> RES OTM: 
    #Unidades escolhidas: ['geramar_ajuste_oil', 'coal_3', 'gas_1', 'gas_2', 'oil_3', 'oil_4']
    #Potencias UTES: [72.0, 87.5, 50.0, 100.0, 12.0, 12.0]
    #Potencias minimas UTES: [24, 36, 25, 25, 2, 5]
    #Rampas UTES: [24.0, 7.5, 20.0, 10.0, 6.0, 12.0]
    # Custo anualizado total (M$/ano aprox.): 35.7364
    #  35.7364
   
    #Unidades escolhidas:: ['geramar_ajuste_oil', 'coal_1', 'coal_4', 'gas_1', 'gas_2']
    #rampas maior_rampa & flex_multiplier=1.5
    #---> RES OTM: 
    #Unidades escolhidas: ['geramar_ajuste_oil', 'coal_1', 'coal_4', 'gas_1', 'gas_2']
    #Potencias UTES: [72.0, 80.0, 72.0, 50.0, 100.0]
    #Potencias minimas UTES: [24, 33, 25, 25, 25]
    #Rampas UTES: [24.0, 30.0, 7.5, 20.0, 10.0]
    # custo  50.3234

    # #rampas maior_rampa & flex_multiplier=2
    #Unidades escolhidas: ['geramar_ajuste_oil', 'coal_1', 'p_itaqui_carvao', 'gas_1', 'oil_3', 'oil_4']
    #Potencias UTES: [72.0, 80.0, 350.0, 50.0, 12.0, 12.0]
    #Potencias minimas UTES: [24, 33, 240, 25, 2, 5]
    #Rampas UTES: [24.0, 30.0, 60.0, 20.0, 6.0, 12.0]
    #Custo anualizado total (M$/ano aprox.): 109.9946
    # custo  109.9946